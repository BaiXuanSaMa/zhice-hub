import { ShieldAlert, ShieldCheck } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import type { VerifyResult } from "@/lib/types";

/** 逐句校验结论（契约 §3.3 verify_answer）：通过/待核实。 */
export function VerifyBadge({ verify }: { verify: VerifyResult }) {
  if (verify.pass) {
    return (
      <Badge variant="ok">
        <ShieldCheck className="size-3" />
        数字与引用已校验
      </Badge>
    );
  }
  return (
    <Badge variant="warn" title={verify.problems.join("；")}>
      <ShieldAlert className="size-3" />
      待核实 {verify.problems.length} 项
    </Badge>
  );
}
