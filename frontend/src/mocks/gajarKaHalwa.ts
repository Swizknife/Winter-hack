import type { Job, RecipeBundle, RecipeVersionSummary, Evidence } from "../api/types";

const now = "2026-12-18T10:00:00Z";

export const mockJobs: Job[] = [
  {
    id: "job_gajar_01",
    status: "NEEDS_REVIEW",
    createdAt: "2026-12-18T09:50:00Z",
    updatedAt: "2026-12-18T09:58:00Z",
    attempts: 1,
    currentRecipeVersion: 1,
    languageHint: "hi-en",
    media: { durationS: 214, videoCodec: "h264", audioCodec: "aac" },
    stageProgress: { normalize: "done", transcribe: "done", frames: "done", speech_normalize: "done", vision: "done", align: "done", synthesize: "done", validate: "done" },
  },
  {
    id: "job_chai_02",
    status: "READY",
    createdAt: "2026-12-17T16:20:00Z",
    updatedAt: "2026-12-17T16:29:00Z",
    attempts: 1,
    currentRecipeVersion: 2,
    languageHint: "hi-en",
    media: { durationS: 148, videoCodec: "h264", audioCodec: "aac" },
    stageProgress: { normalize: "done", transcribe: "done", frames: "done", speech_normalize: "done", vision: "done", align: "done", synthesize: "done", validate: "done" },
  },
];

export const mockEvidence: Evidence[] = [
  { id: "e-0001", type: "transcript", startS: 12.4, endS: 18.2, utteranceIds: ["u-003"], quoteOriginal: "थोड़ा सा घी डाल दो कड़ाही में", quoteTranslated: "Add a little ghee to the pan", confidenceLabel: "High", why: "The cook states the ingredient and action clearly." },
  { id: "e-0002", type: "frame", startS: 18.5, endS: 18.5, frameIds: ["f-018500"], observation: "A spoon adds a fat into a heated pan.", confidenceLabel: "Medium", why: "The spoon is visible, but the spoon size is not readable." },
  { id: "e-0003", type: "transcript", startS: 34.0, endS: 41.5, utteranceIds: ["u-007"], quoteOriginal: "अब इसमें कद्दूकस की हुई गाजर डालो", quoteTranslated: "Now add the grated carrots", confidenceLabel: "High", why: "Ingredient and action are spoken clearly." },
  { id: "e-0004", type: "frame", startS: 62.0, endS: 62.0, frameIds: ["f-062000"], observation: "Carrots soften and release moisture in the pan.", confidenceLabel: "High", why: "Visual change is visible across frames." },
  { id: "e-0005", type: "transcript", startS: 118.0, endS: 126.0, utteranceIds: ["u-018"], quoteOriginal: "जब तक गाजर नरम न हो जाए, चलाते रहो", quoteTranslated: "Keep stirring until the carrots turn soft", confidenceLabel: "High", why: "The doneness cue is spoken." },
];

export const mockRecipeV1: RecipeBundle = {
  recipe: {
    id: "recipe_gajar_01",
    jobId: "job_gajar_01",
    version: 1,
    title: "Dadi's Gajar ka Halwa",
    language: "hi-en",
    servings: "4 servings (estimated)",
    createdAt: now,
    createdBy: "system",
    changeSummary: "Initial draft generated from video evidence.",
    hasOpenClarifications: true,
    ingredients: [
      { id: "i-01", name: "Ghee", quantity: { status: "estimated", display: "1 spoonful (size unconfirmed)", clarificationId: "c-01" }, provenance: "spoken_and_visual", notes: "Seen added to a hot pan; spoon size unclear." },
      { id: "i-02", name: "Grated carrots", quantity: { status: "estimated", display: "about 4 cups (loose)", clarificationId: "c-02" }, provenance: "spoken_and_visual" },
      { id: "i-03", name: "Milk", quantity: { status: "unknown", display: "amount not confirmed", clarificationId: "c-03" }, provenance: "visual" },
      { id: "i-04", name: "Sugar", quantity: { status: "estimated", display: "a small bowl (unconfirmed)", clarificationId: "c-04" }, provenance: "spoken" },
      { id: "i-05", name: "Cardamom", quantity: { status: "unknown", display: "amount not confirmed" }, provenance: "spoken" },
    ],
    steps: [
      { id: "s-01", order: 1, instructionEn: "Heat ghee in a heavy pan.", instructionOriginal: "कड़ाही में घी गरम करो।", startS: 12.4, endS: 22.0, ingredientIds: ["i-01"], evidenceIds: ["e-0001", "e-0002"], provenance: "spoken_and_visual", checkpoint: { frameId: "f-018500", timestampS: 18.5, caption: "Ghee melting in the pan." } },
      { id: "s-02", order: 2, instructionEn: "Add grated carrots and stir to coat them in ghee.", instructionOriginal: "गाजर डालकर घी में मिलाओ।", startS: 34.0, endS: 52.0, ingredientIds: ["i-01", "i-02"], evidenceIds: ["e-0003"], provenance: "spoken_and_visual", checkpoint: { frameId: "f-041000", timestampS: 41.0, caption: "Grated carrots added to the pan." } },
      { id: "s-03", order: 3, instructionEn: "Cook the carrots, stirring occasionally, until they soften and look glossy.", instructionOriginal: "गाजर नरम होने तक पकाओ।", startS: 62.0, endS: 126.0, ingredientIds: ["i-02"], evidenceIds: ["e-0004", "e-0005"], provenance: "spoken_and_visual", checkpoint: { frameId: "f-110000", timestampS: 110.0, caption: "Carrots softened and glossier." } },
      { id: "s-04", order: 4, instructionEn: "Add milk and cook until it is absorbed (amount needs confirmation).", instructionOriginal: "दूध डालकर पकाओ।", startS: 130.0, endS: 165.0, ingredientIds: ["i-02", "i-03"], evidenceIds: ["e-0004"], provenance: "spoken" },
      { id: "s-05", order: 5, instructionEn: "Add sugar and cardamom, then cook until the halwa comes together.", instructionOriginal: "चीनी और इलायची डालो।", startS: 170.0, endS: 205.0, ingredientIds: ["i-04", "i-05"], evidenceIds: ["e-0005"], provenance: "spoken" },
    ],
    clarifications: [
      { id: "c-01", targetId: "i-01", targetType: "ingredient", question: "At 00:18, the cook added one spoonful of ghee. Was it a teaspoon, tablespoon, another amount, or should we leave it as one spoonful?", status: "open", allowKeepApproximate: true, allowUnknown: true, evidenceIds: ["e-0001", "e-0002"], options: [
        { id: "opt-1", label: "1 teaspoon", quantity: { status: "confirmed", display: "1 tsp", amount: 1, unit: "tsp" } },
        { id: "opt-2", label: "1 tablespoon", quantity: { status: "confirmed", display: "1 tbsp", amount: 1, unit: "tbsp" } },
      ]},
      { id: "c-02", targetId: "i-02", targetType: "ingredient", question: "The carrots look like about 4 cups grated. Do you want to confirm an amount, or keep it approximate?", status: "open", allowKeepApproximate: true, allowUnknown: true, evidenceIds: ["e-0003"], options: [
        { id: "opt-1", label: "4 cups (grated)", quantity: { status: "confirmed", display: "4 cups", amount: 4, unit: "cup" } },
        { id: "opt-2", label: "500 g", quantity: { status: "confirmed", display: "500 g", amount: 500, unit: "g" } },
      ]},
      { id: "c-03", targetId: "i-03", targetType: "ingredient", question: "Milk was added, but the amount is not visible or spoken. Add the amount you remember, or leave it unknown.", status: "open", allowKeepApproximate: false, allowUnknown: true, evidenceIds: ["e-0004"], options: [
        { id: "opt-1", label: "1 cup", quantity: { status: "confirmed", display: "1 cup", amount: 1, unit: "cup" } },
        { id: "opt-2", label: "2 cups", quantity: { status: "confirmed", display: "2 cups", amount: 2, unit: "cup" } },
      ]},
    ],
  },
  evidence: mockEvidence,
  utterances: [
    { id: "u-003", startS: 12.4, endS: 18.2, textOriginal: "थोड़ा सा घी डाल दो कड़ाही में", textTranslated: "Add a little ghee to the pan", confidence: 0.96 },
    { id: "u-007", startS: 34.0, endS: 41.5, textOriginal: "अब इसमें कद्दूकस की हुई गाजर डालो", textTranslated: "Now add the grated carrots", confidence: 0.95 },
    { id: "u-018", startS: 118.0, endS: 126.0, textOriginal: "जब तक गाजर नरम न हो जाए, चलाते रहो", textTranslated: "Keep stirring until the carrots turn soft", confidence: 0.93 },
  ],
  frames: [
    { id: "f-018500", timestampS: 18.5, label: "Ghee added" },
    { id: "f-041000", timestampS: 41.0, label: "Carrots added" },
    { id: "f-062000", timestampS: 62.0, label: "Carrots cooking" },
    { id: "f-110000", timestampS: 110.0, label: "Softened carrots" },
  ],
};

export const mockVersions: RecipeVersionSummary[] = [
  { version: 1, createdAt: now, createdBy: "system", changeSummary: "Initial draft generated from video evidence." },
];
