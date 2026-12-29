import { BookMarked } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { Citation } from "@/lib/types";
import { cn } from "@/lib/utils";

export interface CitationListProps {
  citations: Citation[];
  className?: string;
  emptyText?: string;
}

/** 引用标签：命中制度条款时展示出处，悬停看原文摘录。 */
export function CitationList({ citations, className, emptyText = "本次回答未引用资料" }: CitationListProps) {
  if (citations.length === 0) {
    return <p className="text-xs text-muted">{emptyText}</p>;
  }
  return (
    <div className={cn("flex flex-wrap items-center gap-1.5", className)}>
      {citations.map((citation, index) => {
        const heading = citation.heading ?? citation.clause ?? citation.source;
        return (
          <Tooltip key={`${citation.source}-${index}`}>
            <TooltipTrigger asChild>
              <Badge variant="info" className="cursor-help">
                <BookMarked className="size-3" />
                资料{index + 1} · {heading}
              </Badge>
            </TooltipTrigger>
            <TooltipContent side="top" className="max-w-72 text-left">
              <p className="font-medium">{citation.source}</p>
              {citation.snippet ? <p className="mt-1 text-white/85">{citation.snippet}</p> : null}
            </TooltipContent>
          </Tooltip>
        );
      })}
    </div>
  );
}
