/* What the chat page's parts share: words for the input (say), and showing the chat again from its end. */
import { createContext, useContext } from "react";

export interface Chat {
  /* put words in the input; `now` sends them as they are */
  say: (text: string, now?: boolean) => void;
  /* the chat again from its end (what was just sent or answered), not at ?say= or #turn-N */
  refreshAtEnd: () => void;
  data: any;
}

export const ChatContext = createContext<Chat | null>(null);

export function useChat(): Chat {
  const chat = useContext(ChatContext);
  if (!chat) throw new Error("useChat outside the chat");
  return chat;
}
