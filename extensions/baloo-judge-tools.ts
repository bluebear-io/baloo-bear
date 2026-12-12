import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type, type Static } from "typebox";

// The coding standards judge answers by calling one of these tools, never in text: PI checks the
// arguments against the schema, a rejected call goes back to the model to fix in the same
// session, and Baloo reads the arguments of the last accepted call.

const Candidate = Type.Object(
  {
    rule: Type.String({
      description: "The instruction's number in SKILL, or its first few words when it has no number",
    }),
    file_path: Type.String({ description: "FILE PATH of the file holding the code, exactly as given" }),
    start_line: Type.Integer({ minimum: 1 }),
    end_line: Type.Integer({ minimum: 1 }),
    what: Type.String({ description: "A few words naming the code" }),
  },
  { additionalProperties: false },
);

const Verdict = Type.Object(
  {
    id: Type.Integer({ minimum: 1, description: "The candidate's id" }),
    rule: Type.String({ description: "As in the candidate" }),
    file_path: Type.String({ description: "As in the candidate" }),
    start_line: Type.Integer({ minimum: 1 }),
    end_line: Type.Integer({ minimum: 1 }),
    caused_by_line: Type.Integer({
      minimum: 0,
      description: "0 when the code is itself on a changed line, otherwise the changed line that causes it",
    }),
    explanation: Type.String({ description: "One sentence on how this code relates to the instruction" }),
    violates: Type.Boolean({ description: "Your verdict, decided after writing the explanation" }),
    instruction_quote: Type.String({
      description: "When violates is true, the instruction copied verbatim from SKILL; otherwise empty",
    }),
    fix_hint: Type.String({
      description: "When violates is true, one sentence on how to change the code; otherwise empty",
    }),
  },
  { additionalProperties: false },
);

const CandidatesParams = Type.Object({ candidates: Type.Array(Candidate) }, { additionalProperties: false });
const VerdictsParams = Type.Object({ verdicts: Type.Array(Verdict) }, { additionalProperties: false });

function accepted() {
  return { content: [{ type: "text" as const, text: "Recorded. Your work is done." }], details: undefined, terminate: true };
}

function backwardsRange(items: { start_line: number; end_line: number }[]): number {
  return items.findIndex((item) => item.end_line < item.start_line);
}

export default function balooJudgeTools(pi: ExtensionAPI): void {
  pi.registerTool({
    name: "submit_candidates",
    label: "Submit candidates",
    description:
      "Submit every place you found, in one call with the full list. This call is your whole answer and ends your work.",
    parameters: CandidatesParams,
    async execute(_toolCallId: string, params: Static<typeof CandidatesParams>) {
      const bad = backwardsRange(params.candidates);
      if (bad >= 0) {
        throw new Error(
          `candidate ${bad + 1} has end_line before start_line; call submit_candidates again with the full, corrected list`,
        );
      }
      return accepted();
    },
  });

  pi.registerTool({
    name: "submit_verdicts",
    label: "Submit verdicts",
    description:
      "Submit one verdict for every candidate, in one call with the full list. This call is your whole answer and ends your work.",
    parameters: VerdictsParams,
    async execute(_toolCallId: string, params: Static<typeof VerdictsParams>) {
      const count = Number(process.env.BALOO_JUDGE_CANDIDATE_COUNT);
      if (!Number.isInteger(count) || count < 1) {
        throw new Error("BALOO_JUDGE_CANDIDATE_COUNT is not set: Baloo started this session wrongly");
      }
      const ids = new Set(params.verdicts.map((v) => v.id));
      const unknown = params.verdicts.filter((v) => v.id > count).map((v) => v.id);
      if (unknown.length || ids.size !== params.verdicts.length) {
        throw new Error(
          `give exactly one verdict per candidate id 1 to ${count}; ${unknown.length ? `ids ${unknown.join(", ")} are not candidates` : "some ids repeat"}. Call submit_verdicts again with the full list`,
        );
      }
      const missing = Array.from({ length: count }, (_, i) => i + 1).filter((id) => !ids.has(id));
      if (missing.length) {
        throw new Error(
          `no verdict for candidates ${missing.join(", ")}; call submit_verdicts again with a verdict for every candidate`,
        );
      }
      const bad = backwardsRange(params.verdicts);
      if (bad >= 0) {
        throw new Error(`verdict ${bad + 1} has end_line before start_line; call submit_verdicts again with the full list`);
      }
      const unquoted = params.verdicts.find((v) => v.violates && (!v.instruction_quote.trim() || !v.fix_hint.trim()));
      if (unquoted) {
        throw new Error(
          `verdict ${unquoted.id} violates but has an empty instruction_quote or fix_hint; call submit_verdicts again with the full list`,
        );
      }
      return accepted();
    },
  });
}
