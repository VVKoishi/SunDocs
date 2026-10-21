import { ComposerPrimitive, MessagePrimitive } from "@assistant-ui/react";
import { QuoteIcon, XIcon } from "lucide-react";
import type { FC } from "react";
import { PageChip } from "./PageChip";
import { ReferenceChips } from "./ReferenceChips";

export const ComposerQuote: FC = () => (
  <ComposerPrimitive.Quote className="mx-1 flex items-start gap-2 rounded-md border-l-2 border-ring/60 bg-muted/60 px-2 py-1.5 text-xs text-muted-foreground">
    <QuoteIcon className="mt-0.5 size-3 shrink-0" />
    <ComposerPrimitive.QuoteText className="line-clamp-3 min-w-0 flex-1 whitespace-pre-wrap" />
    <ComposerPrimitive.QuoteDismiss
      aria-label="Remove quote"
      title="Remove quote"
      className="rounded p-0.5 hover:bg-accent hover:text-foreground"
    >
      <XIcon className="size-3" />
    </ComposerPrimitive.QuoteDismiss>
  </ComposerPrimitive.Quote>
);

export const ComposerTop: FC = () => (
  <div className="flex flex-col gap-1.5">
    <ComposerQuote />
    <PageChip />
    <ReferenceChips />
  </div>
);

export const MessageQuote: FC = () => (
  <MessagePrimitive.Quote>
    {(quote) => (
      <div className="col-start-2 line-clamp-3 max-w-full justify-self-end rounded-md border-l-2 border-ring/60 bg-muted/60 px-2 py-1 text-xs whitespace-pre-wrap text-muted-foreground">
        {quote.text}
      </div>
    )}
  </MessagePrimitive.Quote>
);
