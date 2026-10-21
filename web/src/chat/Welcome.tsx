import { useState, type FC } from "react";
import { HistoryList } from "./HistoryPanel";
import { readHistory } from "./history";
import { loadConversation } from "./persist";
import { chatRuntime } from "./runtime";

/** 新对话页：有历史对话时只显示历史列表；没有历史时显示一行免责声明。输入框固定在底部（由 Thread 负责）。 */
export const Welcome: FC = () => {
  const [count, setCount] = useState(() => readHistory().length);
  return (
    <div className="aui-thread-welcome-root mb-6 flex flex-col gap-5 px-2">
      {count === 0 && (
        <p className="aui-thread-welcome-message-inner text-muted-foreground text-center text-xs leading-5">
          Responses are generated using AI and may contain mistakes.
        </p>
      )}
      <HistoryList
        onChange={setCount}
        onSelect={(conversation) => {
          const runtime = chatRuntime.get();
          if (runtime) loadConversation(runtime, conversation);
        }}
      />
    </div>
  );
};
