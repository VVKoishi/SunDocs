import { useAuiState } from "@assistant-ui/react";
import type { FC } from "react";

export type Usage = {
  model: string;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  total_tokens: number | null;
  seconds: number;
};

const number = (value: number) => value.toLocaleString("en-US");

/** "模型 · 总 token（输入 / 输出）· 耗时"；token 或耗时缺失的部分省略，整体数据不可用时返回 null。 */
export function formatUsage(usage: Usage | undefined): string | null {
  if (!usage || typeof usage.model !== "string" || !usage.model || typeof usage.seconds !== "number") return null;
  const parts = [usage.model];
  const { prompt_tokens: input, completion_tokens: output } = usage;
  const total = typeof usage.total_tokens === "number" ? usage.total_tokens : typeof input === "number" && typeof output === "number" ? input + output : null;
  if (total !== null) {
    const split = typeof input === "number" && typeof output === "number" ? ` (in ${number(input)} / out ${number(output)})` : "";
    parts.push(`${number(total)} tokens${split}`);
  }
  parts.push(`${usage.seconds.toFixed(1)} s`);
  return parts.join(" · ");
}

export const UsageText: FC<{ usage: Usage | undefined }> = ({ usage }) => {
  const text = formatUsage(usage);
  if (!text) return null;
  return <p className="aui-usage mt-2 text-xs text-muted-foreground">{text}</p>;
};

/** 回答末尾的一行小字：使用的模型、消耗的 token、耗时。 */
export const UsageLine: FC = () => {
  const usage = useAuiState((s) => (s.message.metadata?.custom as { usage?: Usage } | undefined)?.usage);
  return <UsageText usage={usage} />;
};
