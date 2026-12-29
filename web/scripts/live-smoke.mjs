#!/usr/bin/env node
/**
 * Live API smoke（R-D2 P2）：对已启动的 C2 FastAPI 做端到端 fetch 冒烟，不依赖浏览器。
 *
 * 用法：
 *   node scripts/live-smoke.mjs                      # 默认 http://127.0.0.1:8000
 *   node scripts/live-smoke.mjs http://host:port
 *   SMOKE_BASE=http://host:port node scripts/live-smoke.mjs
 *
 * 覆盖：健康检查、三角色登录/me、学生数据、教师数据、guidance、CSRF 双提交、
 *      匿名 CR-08（制度可用 / 个人数据 200 登录提示）、真实 SSE（CR-07 顺序）、
 *      越权 403（CR-06）、admin eval/runs（含 user_id）/policy。
 * 输出逐项 PASS/FAIL，全部通过 exit 0，否则 exit 1。
 */
const BASE = (process.argv[2] || process.env.SMOKE_BASE || "http://127.0.0.1:8000").replace(/\/$/, "");
const RESULTS = [];

function record(name, ok, detail = "") {
  RESULTS.push({ name, ok: Boolean(ok), detail });
  console.log((ok ? "PASS " : "FAIL ") + name + (detail ? "  · " + detail : ""));
}

function fail(message) {
  record(message, false);
}

class Session {
  constructor() {
    this.cookies = new Map();
  }
  cookieHeader() {
    return [...this.cookies.entries()].map(([key, value]) => key + "=" + value).join("; ");
  }
  storeCookies(response) {
    const list = typeof response.headers.getSetCookie === "function" ? response.headers.getSetCookie() : [];
    for (const cookie of list) {
      const pair = cookie.split(";")[0] || "";
      const index = pair.indexOf("=");
      if (index > 0) this.cookies.set(pair.slice(0, index), pair.slice(index + 1));
    }
  }
  csrf() {
    return this.cookies.get("csrf_token") || "";
  }
  async request(method, path, options = {}) {
    const { json, csrf = true, headers = {} } = options;
    const finalHeaders = { Accept: "application/json", ...headers };
    if (this.cookies.size > 0) finalHeaders.Cookie = this.cookieHeader();
    // 允许调用方显式传入 X-CSRF-Token（用于"错误 token → 403"负例），否则用会话里的 token
    if (csrf && method !== "GET" && !Object.keys(finalHeaders).some((key) => key.toLowerCase() === "x-csrf-token")) {
      finalHeaders["X-CSRF-Token"] = this.csrf();
    }
    let body;
    if (json !== undefined) {
      finalHeaders["Content-Type"] = "application/json";
      body = JSON.stringify(json);
    }
    const response = await fetch(BASE + path, { method, headers: finalHeaders, body });
    this.storeCookies(response);
    const text = await response.text();
    let data = null;
    try {
      data = text ? JSON.parse(text) : null;
    } catch {
      data = null;
    }
    return { status: response.status, data, text };
  }
  get(path, options) {
    return this.request("GET", path, options);
  }
  post(path, json, options = {}) {
    return this.request("POST", path, { json, ...options });
  }
}

function parseSSE(text) {
  const frames = text.replace(/\r\n/g, "\n").split("\n\n");
  const events = [];
  for (const frame of frames) {
    let name = "";
    const dataLines = [];
    for (const line of frame.split("\n")) {
      if (!line || line.startsWith(":")) continue;
      const index = line.indexOf(":");
      const field = index === -1 ? line : line.slice(0, index);
      const value = index === -1 ? "" : line.slice(index + 1).trimStart();
      if (field === "event") name = value;
      else if (field === "data") dataLines.push(value);
    }
    if (name && dataLines.length > 0) {
      let data = null;
      try {
        data = JSON.parse(dataLines.join("\n"));
      } catch {
        data = null;
      }
      events.push({ event: name, data });
    }
  }
  return events;
}

async function login(role, username, password = "demo123") {
  const session = new Session();
  const response = await session.post("/api/auth/login", { role, username, password }, { csrf: false });
  return { session, response };
}

async function main() {
  console.log("[live-smoke] base = " + BASE);

  // 1) 健康检查
  const health = await new Session().get("/healthz");
  record("GET /healthz 200", health.status === 200, "status=" + health.status);
  const ready = await new Session().get("/readyz");
  record("GET /readyz 200", ready.status === 200, "status=" + ready.status);

  // 2) 未登录 /me 401 信封
  const anonymous = new Session();
  const anonymousMe = await anonymous.get("/api/auth/me");
  record(
    "未登录 GET /api/auth/me 401 + AUTH_REQUIRED",
    anonymousMe.status === 401 && anonymousMe.data?.error?.code === "AUTH_REQUIRED",
    "status=" + anonymousMe.status + " code=" + (anonymousMe.data?.error?.code || ""),
  );

  // 3) 学生：登录 + 数据
  const studentLogin = await login("student", "9900000003");
  record("学生登录 200", studentLogin.response.status === 200, "status=" + studentLogin.response.status);
  const student = studentLogin.session;
  const studentMe = await student.get("/api/auth/me");
  record("学生 /me 200 且角色正确", studentMe.status === 200 && studentMe.data?.role === "student");
  const profile = await student.get("/api/student/profile");
  record(
    "学生 /profile 200（student/sutuo/academic）",
    profile.status === 200 && Boolean(profile.data?.student) && Boolean(profile.data?.sutuo) && Boolean(profile.data?.academic),
    "student=" + (profile.data?.student?.name || ""),
  );
  const sutuo = await student.get("/api/student/sutuo");
  record("学生 /sutuo 200", sutuo.status === 200 && Boolean(sutuo.data?.diagnosis), "modules=" + (sutuo.data?.diagnosis?.modules?.length ?? 0));
  const academic = await student.get("/api/student/academic");
  record("学生 /academic 200", academic.status === 200 && Boolean(academic.data?.progress), "credits=" + (academic.data?.progress?.credits?.passed ?? "?"));

  // 4) CSRF 双提交
  const noCsrf = await student.post("/api/feedback", { run_id: "smoke", rating: 5 }, { csrf: false });
  record("CSRF 缺失 → 403", noCsrf.status === 403, "status=" + noCsrf.status);
  const wrongCsrf = await student.post("/api/feedback", { run_id: "smoke", rating: 5 }, { headers: { "X-CSRF-Token": "wrong-token" } });
  record("CSRF 错误 → 403", wrongCsrf.status === 403, "status=" + wrongCsrf.status);
  const okCsrf = await student.post("/api/feedback", { run_id: "smoke", rating: 5 });
  record("CSRF 正确 → 204", okCsrf.status === 204, "status=" + okCsrf.status);

  // 5) 真实 SSE（CR-07）
  const sse = await student.request("POST", "/api/chat/stream", {
    json: { message: "省级竞赛二等奖加几分？", session_id: null },
    headers: { Accept: "text/event-stream" },
  });
  const events = parseSSE(sse.text);
  const order = events.map((item) => item.event);
  const okSse =
    sse.status === 200 &&
    order[0] === "meta" &&
    order.at(-1) === "done" &&
    order.includes("citations") &&
    order.includes("verify") &&
    order.includes("token");
  record("SSE CR-07 顺序（meta→…→done）", okSse, "events=" + order.join(","));

  // 6) 匿名 CR-08
  const anonChat = await anonymous.post("/api/chat", { message: "素拓规则是什么？", session_id: null });
  record("匿名制度问答 200", anonChat.status === 200 && anonChat.data?.intent !== "auth_required", "intent=" + (anonChat.data?.intent || ""));
  const anonPersonal = await anonymous.post("/api/chat", { message: "我的素拓还差多少分？", session_id: null });
  record(
    "匿名个人数据 200 + 登录提示",
    anonPersonal.status === 200 &&
      anonPersonal.data?.intent_label === "需要登录" &&
      anonPersonal.data?.session_id === "",
    "label=" + (anonPersonal.data?.intent_label || ""),
  );

  // 7) 教师
  const teacherLogin = await login("teacher", "T9900001");
  const teacher = teacherLogin.session;
  record("教师登录 200", teacherLogin.response.status === 200);
  const overview = await teacher.get("/api/teacher/overview");
  record("教师 /overview 200", overview.status === 200 && Array.isArray(overview.data?.rows), "rows=" + (overview.data?.rows?.length ?? 0));
  const workload = await teacher.get("/api/teacher/workload?year=2024");
  record(
    "教师 /workload 200",
    workload.status === 200 && Array.isArray(workload.data?.rows),
    "total=" + (workload.data?.total ?? "?") + " rows=" + (workload.data?.rows?.length ?? 0),
  );
  const guidance = await teacher.get("/api/policy/guidance?task=workload_statistics");
  record("教师 guidance 200", guidance.status === 200 && Array.isArray(guidance.data?.steps), "steps=" + (guidance.data?.steps?.length ?? 0));
  const crossTeacher = await teacher.get("/api/teacher/workload?year=2024&teacher_id=T9900003");
  record("CR-06 教师查他人工作量 403", crossTeacher.status === 403, "status=" + crossTeacher.status);

  // 8) 学生越权
  const studentTeacher = await student.get("/api/teacher/overview");
  record("CR-06 学生访问教师端点 403", studentTeacher.status === 403, "status=" + studentTeacher.status);

  // 9) 管理员
  const adminLogin = await login("admin", "T9900002");
  const admin = adminLogin.session;
  record("管理员登录 200", adminLogin.response.status === 200, "role=" + (adminLogin.response.data?.role || ""));
  const evalSummary = await admin.get("/api/admin/eval/summary");
  record("admin /eval/summary 200", evalSummary.status === 200 && Boolean(evalSummary.data?.generated_at));
  const runs = await admin.get("/api/admin/runs?limit=5");
  const hasUserId = Array.isArray(runs.data?.items) && runs.data.items.every((item) => "user_id" in item);
  record("admin /runs 200 且含 user_id", runs.status === 200 && hasUserId, "items=" + (runs.data?.items?.length ?? 0));
  const documents = await admin.get("/api/policy/documents");
  record("admin /policy/documents 200", documents.status === 200 && Array.isArray(documents.data?.items), "total=" + (documents.data?.total ?? 0));

  const failed = RESULTS.filter((item) => !item.ok);
  console.log("\n[live-smoke] " + (RESULTS.length - failed.length) + "/" + RESULTS.length + " passed");
  if (failed.length > 0) {
    console.log("[live-smoke] FAILED: " + failed.map((item) => item.name).join(" | "));
    process.exitCode = 1;
  } else {
    console.log("[live-smoke] PASS");
  }
}

main().catch((error) => {
  console.error("[live-smoke] FAILED: " + (error instanceof Error ? error.message : String(error)));
  process.exitCode = 1;
});