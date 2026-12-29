/**
 * 展示层格式化：契约 N-05 要求 API 输出 ISO-8601（Z），前端按本地时区显示。
 * 统一走 Intl，避免手写补零与地区差异。
 */

const numberFormatter = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 });

export function formatNumber(value: number | null | undefined, digits?: number): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  if (digits === undefined) return numberFormatter.format(value);
  return new Intl.NumberFormat("zh-CN", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(value);
}

/** 分值：整数不带小数，非整数保留 1~2 位。 */
export function formatPoints(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  if (Number.isInteger(value)) return formatNumber(value, 0);
  const oneDecimal = Math.abs(value * 10 - Math.round(value * 10)) < 1e-6;
  return formatNumber(value, oneDecimal ? 1 : 2);
}

/**
 * 比例（0~1）→ 百分比文本。0.877 -> "87.7%"。
 * 后端凡是字段名叫 *_rate / share / ratio 的都走这里。
 */
export function formatRatio(ratio: number | null | undefined, digits = 1): string {
  if (ratio === null || ratio === undefined || Number.isNaN(ratio)) return "—";
  return new Intl.NumberFormat("zh-CN", {
    style: "percent",
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(ratio);
}

/**
 * 已经是百分数的数值 → 文本，不再乘 100。50 -> "50%"，87.65 -> "87.7%"。
 * 用于后端直接给 0~100 口径的字段（如评测报告里的百分比）。
 */
export function formatPercentValue(percent: number | null | undefined, digits = 1): string {
  if (percent === null || percent === undefined || Number.isNaN(percent)) return "—";
  return new Intl.NumberFormat("zh-CN", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(percent) + "%";
}

export function formatCny(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined) return "—";
  return new Intl.NumberFormat("zh-CN", {
    style: "currency",
    currency: "CNY",
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(value);
}

/**
 * 解析时间字符串。
 *
 * 契约 N-05 要求后端输出 ISO-8601（带 Z）。但历史数据/老库里有
 * "YYYY-MM-DD HH:MM:SS" 这种以空格分隔且不带时区的写法——Safari（及部分
 * 旧 WebKit）会把它判为 Invalid Date，导致整列显示 "—"。这里显式兜底：
 * 1. 空格分隔的日期时间补成 "T"，符合 ES 规范的 Date Time String Format；
 * 2. 原本就没有时区信息的，按本地时间解释（老数据就是本地时间），
 *    不强行补 Z，避免东部时区整体偏移 8 小时。
 */
function toDate(value: string | null | undefined): Date | null {
  if (!value) return null;
  const direct = new Date(value);
  if (!Number.isNaN(direct.getTime())) return direct;

  const legacy = /^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}(?::\d{2})?)(?:\.\d+)?$/.exec(value.trim());
  if (legacy) {
    const normalized = new Date(legacy[1] + "T" + legacy[2]);
    if (!Number.isNaN(normalized.getTime())) return normalized;
  }

  // 纯日期 "YYYY-MM-DD" 在部分环境同样解析不稳，补一个本地零点
  const dateOnly = /^(\d{4}-\d{2}-\d{2})$/.exec(value.trim());
  if (dateOnly) {
    const normalized = new Date(dateOnly[1] + "T00:00:00");
    if (!Number.isNaN(normalized.getTime())) return normalized;
  }
  return null;
}

export function formatDate(value: string | null | undefined): string {
  const date = toDate(value);
  if (!date) return "—";
  return new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium" }).format(date);
}

export function formatDateTime(value: string | null | undefined): string {
  const date = toDate(value);
  if (!date) return "—";
  return new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" }).format(date);
}

export function formatLatency(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "—";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(2)} s`;
}

export function truncate(text: string, max = 60): string {
  return text.length > max ? text.slice(0, max) + "…" : text;
}

/**
 * 列表 key：
 * - 后端文案（reasons / risks / warnings / clause 引用）经常出现重复字符串，
 *   直接 key={text} 会让 React 警告并导致复用错位；
 * - 先用内容做前缀（调试时可读），再拼下标保证唯一。
 */
export function keyOf(prefix: string, index: number): string {
  const safe = prefix.length > 40 ? prefix.slice(0, 40) : prefix;
  return `${safe}-${index}`;
}
