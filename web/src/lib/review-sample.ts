/**
 * 材料初审演示批次（D2）。
 *
 * 说明：`POST /api/teacher/review` 由后端规则引擎真实复算（不接受手填分数），本文件只提供
 * 一批可被素拓规则匹配的"申报行"，用于演示初审链路；正式使用时应由 Excel 导入生成 rows。
 *
 * 2026-11-26 更新：后端 task-26 已修复"无法归类行"候选解包 500（workload 交付），
 * 因此演示批次包含 1 条无法归类的行，用于展示"退回 + 前 3 个候选 + 条款依据"的真实链路。
 */
export interface ReviewSampleRow extends Record<string, unknown> {
  学号: string;
  姓名: string;
  活动名称: string;
  模块: string;
  时长?: number;
  次数?: number;
  申报学分: number;
  证明材料?: string;
}

export const REVIEW_SAMPLE_ROWS: ReviewSampleRow[] = [
  {
    学号: "9900000003",
    姓名: "示例学生03",
    活动名称: "志愿服务",
    模块: "社会实践",
    时长: 6,
    申报学分: 0.4,
    证明材料: "志愿证明.pdf",
  },
  {
    学号: "9900000001",
    姓名: "示例学生01",
    活动名称: "志愿服务",
    模块: "社会实践",
    时长: 9,
    申报学分: 0.6,
    证明材料: "志愿证明.pdf",
  },
  {
    学号: "9900000002",
    姓名: "示例学生02",
    活动名称: "学术报告",
    模块: "学术科技",
    次数: 3,
    申报学分: 0.6,
    证明材料: "签到表.jpg",
  },
  {
    学号: "9900000002",
    姓名: "示例学生02",
    活动名称: "无法归类的校园活动（演示）",
    模块: "文化艺术",
    申报学分: 1,
  },
];

export const REVIEW_SAMPLE_HEADERS = Object.keys(REVIEW_SAMPLE_ROWS[0] ?? {});