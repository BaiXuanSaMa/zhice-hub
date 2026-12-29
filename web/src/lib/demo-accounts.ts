/**
 * 离线演示账号数据（DEV / mock / VITE_DEMO_ACCOUNTS=1 时才被动态加载）。
 *
 * 为什么单独成文件：这样生产默认构建（VITE_USE_MOCK 未设置、DEV=false）里
 * 既不会出现 demo123，也不会出现账号列表明文——Rollup 会把未使用的动态 import chunk 丢弃。
 * 账号与服务端 api/seed.py 的 seed 结果一致（CR-05），密码仅用于离线演示。
 */
import type { Role } from "./types";

export const DEMO_PASSWORD = "demo123";

export interface DemoAccount {
  role: Role;
  username: string;
  password: string;
  note: string;
}

export const DEMO_ACCOUNTS: DemoAccount[] = [
  { role: "student", username: "9900000003", password: DEMO_PASSWORD, note: "示例学生03 · 素拓已达标，模块不均衡" },
  { role: "student", username: "9900000001", password: DEMO_PASSWORD, note: "示例学生01 · 有挂科待跟进" },
  { role: "student", username: "9900000002", password: DEMO_PASSWORD, note: "示例学生02 · 重点预警" },
  { role: "teacher", username: "T9900001", password: DEMO_PASSWORD, note: "示例教师01 · 示例学院" },
  { role: "teacher", username: "T9900003", password: DEMO_PASSWORD, note: "示例教师02 · 示例第二学院" },
  { role: "admin", username: "T9900002", password: DEMO_PASSWORD, note: "示例管理员01 · 全校范围" },
];
