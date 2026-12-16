import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";

export default function sessionName(pi: ExtensionAPI) {
  pi.on("before_agent_start", ({ systemPromptOptions }, { sessionManager }) => {
    const { selectedTools, promptGuidelines } = systemPromptOptions;
    if (!selectedTools.includes("rename_session")) return;
    if (!sessionManager.getSessionFile()) {
      systemPromptOptions.selectedTools = selectedTools.filter(
        (name) => name !== "rename_session",
      );
      return;
    }

    const title = pi.getSessionName();
    promptGuidelines.push(
      `Current session title: ${title ? JSON.stringify(title) : "(unnamed)"}. Use rename_session once the task is clear and whenever the focus changes enough that the title no longer fits, even if set manually. Keep it stable through routine follow-ups.`,
    );
  });

  pi.registerTool({
    name: "rename_session",
    label: "Rename session",
    description:
      "Set a short, searchable title for the current task in /resume and the terminal. Use 2–6 words, e.g. 'Lumis: Sheets HTTP edits'. Omit sensitive details.",
    parameters: Type.Object({
      title: Type.String({ minLength: 1, maxLength: 64 }),
    }),
    async execute(_id, { title }) {
      const name = title.replace(/[\s\p{Cc}]+/gu, " ").trim();
      if (!name) throw new Error("Session title cannot be blank.");
      if (name !== pi.getSessionName()) pi.setSessionName(name);
      return {
        content: [{ type: "text", text: `Session: ${name}` }],
        details: undefined,
      };
    },
  });
}
