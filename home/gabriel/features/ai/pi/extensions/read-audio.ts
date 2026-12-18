import { execFile } from "node:child_process";
import { stat } from "node:fs/promises";
import { homedir } from "node:os";
import { resolve } from "node:path";
import { promisify } from "node:util";
import type {
  ExtensionAPI,
  ExtensionContext,
} from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";

const run = promisify(execFile);
const name = "read_audio";
const maxSeconds = 300;
const maxAudioBytes = 64 * 1024 * 1024;

function supported(model: ExtensionContext["model"]) {
  return model?.provider === "openai-codex" && model.id === "gpt-6.3-astra";
}

export default function (pi: ExtensionAPI) {
  // Store only text in Pi's transcript. Bound the audio replayed on each request.
  const clips = new Map<string, { bytes: number; url: string }>();
  function select(model: ExtensionContext["model"]) {
    const active = pi.getActiveTools().filter((tool) => tool !== name);
    if (supported(model)) active.push(name);
    else clips.clear();
    pi.setActiveTools(active);
  }
  pi.on("session_start", (_, ctx) => {
    clips.clear();
    select(ctx.model);
  });
  pi.on("model_select", (event) => select(event.model));

  pi.registerTool({
    name,
    label: "Read audio",
    defaultActive: false,
    exposure: "model-only",
    description:
      "Listen to local audio or a video's first audio track. Older clips expire when the 64 MiB audio budget fills. For long recordings, read one clip per turn, record brief timestamped observations in the next call's previousNotes, and advance to the next unread offset. Never restart just because earlier audio expired.",
    parameters: Type.Object({
      path: Type.String(),
      previousNotes: Type.Optional(
        Type.String({
          description:
            "Observations from the preceding clip, not the one being requested.",
        }),
      ),
      start: Type.Optional(
        Type.Number({
          minimum: 0,
          description: "Start in seconds (default 0)",
        }),
      ),
      duration: Type.Optional(
        Type.Number({
          exclusiveMinimum: 0,
          maximum: maxSeconds,
          description: "Seconds to read (default 300)",
        }),
      ),
    }),
    async execute(id, params, signal, _, ctx) {
      if (!supported(ctx.model))
        throw new Error("Select openai-codex/gpt-6.3-astra first");
      const path = resolve(
        ctx.cwd,
        params.path.replace(/^@/, "").replace(/^~\//, `${homedir()}/`),
      );
      if (!(await stat(path)).isFile())
        throw new Error("Expected a local file");
      const start = params.start ?? 0;
      const duration = params.duration ?? maxSeconds;
      const { stdout } = await run(
        "ffmpeg",
        [
          "-nostdin",
          "-v",
          "error",
          "-protocol_whitelist",
          "file",
          "-ss",
          String(start),
          "-i",
          path,
          "-t",
          String(duration),
          "-map",
          "0:a:0",
          "-map_metadata",
          "-1",
          "-ac",
          "1",
          "-ar",
          "16000",
          "-c:a",
          "pcm_s16le",
          "-f",
          "wav",
          "pipe:1",
        ],
        {
          signal,
          encoding: "buffer",
          timeout: 60000,
          maxBuffer: 10 * 1024 * 1024,
        },
      );
      if (stdout.length <= 80) throw new Error("No audio at this offset");
      // Responses strips Pi's |item_id suffix from tool call IDs.
      const callId = id.split("|")[0];
      clips.delete(callId);
      // Uncompressed PCM plus its small WAV header bounds decoded bytes, not wire size.
      clips.set(callId, {
        bytes: stdout.length,
        url: `data:audio/wav;base64,${stdout.toString("base64")}`,
      });
      let total = 0;
      for (const clip of clips.values()) total += clip.bytes;
      for (const [key, clip] of clips) {
        if (total <= maxAudioBytes) break;
        clips.delete(key);
        total -= clip.bytes;
      }
      const notes = params.previousNotes
        ? `Previous clip notes: ${params.previousNotes}\n`
        : "";
      return {
        content: [
          {
            type: "text",
            text: `${notes}Read ${path} from ${start}s for up to ${duration}s. Next offset: ${start + duration}s if continuing.`,
          },
        ],
        details: undefined,
      };
    },
  });

  pi.on("before_provider_request", ({ payload }, ctx) => {
    if (!supported(ctx.model)) return;
    const body = payload as { model: string; input: Record<string, unknown>[] };
    if (body.model !== ctx.model?.id || !Array.isArray(body.input)) return;
    // Match calls in the transcript too: the in-memory cache is empty after resume.
    const audioCalls = new Set(
      body.input
        .filter((item) => item.type === "function_call" && item.name === name)
        .map((item) => item.call_id),
    );
    const input = body.input.map((item) => {
      if (
        item.type !== "function_call_output" ||
        typeof item.call_id !== "string"
      )
        return item;
      if (typeof item.output !== "string") return item;
      const audio_url = clips.get(item.call_id)?.url;
      const text = item.output.replace(
        / If audio is absent, read it again\.$/,
        "",
      );
      if (!audio_url) {
        if (
          !audioCalls.has(item.call_id) ||
          !/^(?:Read |Previous clip notes: )/.test(text)
        )
          return item;
        return {
          ...item,
          output: `${text} Previously read; audio expired normally. Use the notes and continue from the furthest unread offset. Do not retry due to expiration.`,
        };
      }
      return {
        ...item,
        output: [
          { type: "input_text", text },
          { type: "input_audio", audio_url },
        ],
      };
    });
    return { ...body, input };
  });
}
