import type { Job, RecipeBundle, RecipeVersionSummary, Evidence, Utterance, Frame, MediaUrls, StageName, StageState } from "../api/types";

export type DemoLocale = "en" | "hi";
export interface DemoVideoSource { label: string; src: string; poster?: string; kind: "sample" | "uploaded"; note: string }
export interface DemoJobBundle { job: Job; recipe: RecipeBundle; versions: RecipeVersionSummary[]; media: MediaUrls; video: DemoVideoSource }

export const DEMO_NOTICE = "Demo data: this recipe was generated from a synthetic sample video and transcript for the ANDAAZ SE prototype. It shows the intended experience ? not a real AI extraction.";

const SAMPLE_VIDEO = "https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4";
const POSTER_HALWA = "https://upload.wikimedia.org/wikipedia/commons/thumb/4/40/Gajar_Ka_Halwa.JPG/1280px-Gajar_Ka_Halwa.JPG"; // Wikimedia Commons: actual Gajar ka Halwa (verified)
const POSTER_CHAI = "https://images.unsplash.com/photo-1561336313-0bd5e0b27ec8?auto=format&fit=crop&w=1200&q=80";

function stages(states: Partial<Record<StageName, StageState>>): Partial<Record<StageName, StageState>> {
  return { normalize: "pending", transcribe: "pending", frames: "pending", speech_normalize: "pending", vision: "pending", align: "pending", synthesize: "pending", validate: "pending", ...states };
}

function mkJob(p: Partial<Job> & Pick<Job,"id"|"status"|"createdAt"|"updatedAt">): Job {
  return { attempts: 1, currentRecipeVersion: 1, languageHint: "hi-en", stageProgress: stages({}), media: { durationS: 210 }, ...p };
}

const gajarEvidence: Evidence[] = [
  { id: "e-0001", type: "transcript", startS: 8.2, endS: 14.8, utteranceIds: ["u-001"], quoteOriginal: "Namaste! Aaj hum banayenge Dadi style gajar ka halwa.", quoteTranslated: "Hello! Today we'll make Dadi-style gajar ka halwa.", confidenceLabel: "High", why: "Introductory speech clearly states the dish." },
  { id: "e-0002", type: "transcript", startS: 18.0, endS: 26.5, utteranceIds: ["u-002"], quoteOriginal: "Sabse pehle gajar ko achhe se kaddukas kar lenge.", quoteTranslated: "First, we'll grate the carrots well.", confidenceLabel: "High", why: "Spoken instruction names the ingredient and action." },
  { id: "e-0003", type: "frame", startS: 24.0, endS: 24.0, frameIds: ["f-0240"], observation: "Grated orange carrots piled on a plate beside a grater (demo observation).", confidenceLabel: "High", why: "Visually confirms grated carrots as the base ingredient." },
  { id: "e-0004", type: "transcript", startS: 34.0, endS: 42.0, utteranceIds: ["u-003"], quoteOriginal: "Ab kadhai mein thoda sa ghee bhi daalna hai.", quoteTranslated: "Now add a little ghee to the pan too.", confidenceLabel: "High", why: "Ghee is spoken; the amount is deliberately vague ('thoda sa')." },
  { id: "e-0005", type: "frame", startS: 40.0, endS: 40.0, frameIds: ["f-0400"], observation: "A spoon adds a small amount of ghee into a warm karahi (demo observation).", confidenceLabel: "Medium", why: "Addition is visible, but spoon size cannot be measured from video." },
  { id: "e-0006", type: "transcript", startS: 52.0, endS: 61.0, utteranceIds: ["u-004"], quoteOriginal: "Ab ismein doodh daal denge. Maine lagbhag do cup doodh daala hai.", quoteTranslated: "Now we'll add milk. I've added about two cups of milk.", confidenceLabel: "High", why: "Ingredient and an approximate quantity are spoken." },
  { id: "e-0007", type: "frame", startS: 58.0, endS: 58.0, frameIds: ["f-0580"], observation: "Milk poured from a steel cup into the pan with carrots (demo observation).", confidenceLabel: "Medium", why: "Milk is visible; exact volume is not confirmed by a label." },
  { id: "e-0008", type: "transcript", startS: 78.0, endS: 90.0, utteranceIds: ["u-005"], quoteOriginal: "Ab ise dheemi aanch par pakne denge, beech-beech mein chalate raho.", quoteTranslated: "Now let it cook on low flame, keep stirring in between.", confidenceLabel: "High", why: "Technique and heat level are spoken." },
  { id: "e-0009", type: "frame", startS: 96.0, endS: 96.0, frameIds: ["f-0960"], observation: "Carrots simmer in milk while being stirred on low heat (demo observation).", confidenceLabel: "High", why: "Slow-cooking action is visible over time." },
  { id: "e-0010", type: "transcript", startS: 118.0, endS: 130.0, utteranceIds: ["u-006"], quoteOriginal: "Jab doodh sookh jaaye, cheeni apne taste ke hisaab se daalenge.", quoteTranslated: "When the milk dries up, we'll add sugar according to taste.", confidenceLabel: "High", why: "Timing cue is spoken; sugar amount is explicitly to taste (andaaz)." },
  { id: "e-0011", type: "transcript", startS: 150.0, endS: 162.0, utteranceIds: ["u-007"], quoteOriginal: "Thodi si elaichi powder aur kate hue kaju-badam daal do.", quoteTranslated: "Add a little cardamom powder and some chopped cashews and almonds.", confidenceLabel: "Medium", why: "Ingredients named; amounts not specified." },
  { id: "e-0012", type: "frame", startS: 158.0, endS: 158.0, frameIds: ["f-1580"], observation: "A small pinch of powder and chopped nuts sprinkled over halwa (demo observation).", confidenceLabel: "Medium", why: "Topping action visible; quantity remains unclear." },
  { id: "e-0013", type: "transcript", startS: 185.0, endS: 198.0, utteranceIds: ["u-008"], quoteOriginal: "Bas, hamara Dadi style gajar ka halwa tayyar hai. Garam garam parosiye.", quoteTranslated: "That's it, our Dadi-style gajar ka halwa is ready. Serve it hot.", confidenceLabel: "High", why: "Explicit completion and serving cue." },
];

const gajarUtterances: Utterance[] = [
  { id: "u-001", startS: 8.2, endS: 14.8, textOriginal: "Namaste! Aaj hum banayenge Dadi style gajar ka halwa.", textTranslated: "Hello! Today we'll make Dadi-style gajar ka halwa.", confidence: 0.98 },
  { id: "u-002", startS: 18.0, endS: 26.5, textOriginal: "Sabse pehle gajar ko achhe se kaddukas kar lenge.", textTranslated: "First, we'll grate the carrots well.", confidence: 0.97 },
  { id: "u-003", startS: 34.0, endS: 42.0, textOriginal: "Ab kadhai mein thoda sa ghee bhi daalna hai.", textTranslated: "Now add a little ghee to the pan too.", confidence: 0.96 },
  { id: "u-004", startS: 52.0, endS: 61.0, textOriginal: "Ab ismein doodh daal denge. Maine lagbhag do cup doodh daala hai.", textTranslated: "Now we'll add milk. I've added about two cups of milk.", confidence: 0.95 },
  { id: "u-005", startS: 78.0, endS: 90.0, textOriginal: "Ab ise dheemi aanch par pakne denge, beech-beech mein chalate raho.", textTranslated: "Now let it cook on low flame, keep stirring in between.", confidence: 0.94 },
  { id: "u-006", startS: 118.0, endS: 130.0, textOriginal: "Jab doodh sookh jaaye, cheeni apne taste ke hisaab se daalenge.", textTranslated: "When the milk dries up, we'll add sugar according to taste.", confidence: 0.93 },
  { id: "u-007", startS: 150.0, endS: 162.0, textOriginal: "Thodi si elaichi powder aur kate hue kaju-badam daal do.", textTranslated: "Add a little cardamom powder and some chopped cashews and almonds.", confidence: 0.92 },
  { id: "u-008", startS: 185.0, endS: 198.0, textOriginal: "Bas, hamara Dadi style gajar ka halwa tayyar hai. Garam garam parosiye.", textTranslated: "That's it, our Dadi-style gajar ka halwa is ready. Serve it hot.", confidence: 0.98 },
];

const gajarFrames: Frame[] = [
  { id: "f-0240", timestampS: 24.0, label: "Grated carrots (demo)" },
  { id: "f-0400", timestampS: 40.0, label: "Ghee added (demo)" },
  { id: "f-0580", timestampS: 58.0, label: "Milk poured (demo)" },
  { id: "f-0960", timestampS: 96.0, label: "Simmering on low flame (demo)" },
  { id: "f-1580", timestampS: 158.0, label: "Nuts & cardamom finish (demo)" },
];

const gajarRecipeV1: RecipeBundle = {
  recipe: {
    id: "recipe_gajar_01", jobId: "job_gajar_01", version: 1, title: "Dadi's Gajar ka Halwa",
    language: "hi-en", servings: "4 servings (estimated)", createdAt: "2026-12-18T09:58:00Z", createdBy: "system",
    changeSummary: "Initial draft generated from demo video evidence.", hasOpenClarifications: true,
    ingredients: [
      { id: "i-01", name: "Grated carrots", quantity: { status: "observed", display: "4 cups (grated)", amount: 4, unit: "cup" }, provenance: "spoken_and_visual", notes: "Clearly spoken and visible as grated carrots." },
      { id: "i-02", name: "Milk", quantity: { status: "estimated", display: "about 2 cups", amount: 2, unit: "cup", clarificationId: "c-02" }, provenance: "spoken_and_visual", notes: "Cook said \"about two cups\"; not measured on camera." },
      { id: "i-03", name: "Ghee", quantity: { status: "estimated", display: "a little (thoda sa) ? amount unconfirmed", clarificationId: "c-01" }, provenance: "spoken_and_visual", notes: "Seen added to a hot pan; spoon size unclear." },
      { id: "i-04", name: "Sugar", quantity: { status: "estimated", display: "to taste (apne taste ke hisaab se)", clarificationId: "c-03" }, provenance: "spoken", notes: "Cook explicitly said by taste/andaaz." },
      { id: "i-05", name: "Cardamom powder", quantity: { status: "estimated", display: "a little (thodi si) ? unconfirmed", clarificationId: "c-04" }, provenance: "spoken_and_visual" },
      { id: "i-06", name: "Cashews", quantity: { status: "unknown", display: "amount not confirmed (chopped)", clarificationId: "c-05" }, provenance: "spoken_and_visual", notes: "Mentioned as chopped kaju; amount not stated." },
      { id: "i-07", name: "Almonds", quantity: { status: "unknown", display: "amount not confirmed (chopped)", clarificationId: "c-05" }, provenance: "spoken_and_visual", notes: "Mentioned as chopped badam; amount not stated." },
    ],
    steps: [
      { id: "s-01", order: 1, instructionEn: "Grate the carrots well.", instructionOriginal: "Sabse pehle gajar ko achhe se kaddukas kar lenge.", startS: 18.0, endS: 30.0, ingredientIds: ["i-01"], evidenceIds: ["e-0002", "e-0003"], provenance: "spoken_and_visual", checkpoint: { frameId: "f-0240", timestampS: 24.0, caption: "Grated carrots ready." } },
      { id: "s-02", order: 2, instructionEn: "Heat a little ghee in a heavy pan (kadhai).", instructionOriginal: "Ab kadhai mein thoda sa ghee bhi daalna hai.", startS: 34.0, endS: 45.0, ingredientIds: ["i-03"], evidenceIds: ["e-0004", "e-0005"], provenance: "spoken_and_visual", checkpoint: { frameId: "f-0400", timestampS: 40.0, caption: "Ghee added to kadhai." } },
      { id: "s-03", order: 3, instructionEn: "Add the grated carrots and pour in the milk (about 2 cups). Stir to combine.", instructionOriginal: "Ab ismein doodh daal denge. Maine lagbhag do cup doodh daala hai.", startS: 52.0, endS: 75.0, ingredientIds: ["i-01", "i-02"], evidenceIds: ["e-0006", "e-0007"], provenance: "spoken_and_visual", checkpoint: { frameId: "f-0580", timestampS: 58.0, caption: "Milk poured in." } },
      { id: "s-04", order: 4, instructionEn: "Cook on low flame, stirring occasionally, until the milk is absorbed and the carrots soften.", instructionOriginal: "Ab ise dheemi aanch par pakne denge, beech-beech mein chalate raho.", startS: 78.0, endS: 115.0, statedDurationS: 600, ingredientIds: ["i-01", "i-02"], evidenceIds: ["e-0008", "e-0009"], provenance: "spoken_and_visual", checkpoint: { frameId: "f-0960", timestampS: 96.0, caption: "Simmering on low flame." } },
      { id: "s-05", order: 5, instructionEn: "When the milk has reduced, add sugar to taste and stir until the halwa comes together.", instructionOriginal: "Jab doodh sookh jaaye, cheeni apne taste ke hisaab se daalenge.", startS: 118.0, endS: 145.0, ingredientIds: ["i-04"], evidenceIds: ["e-0010"], provenance: "spoken" },
      { id: "s-06", order: 6, instructionEn: "Finish with a little cardamom powder and chopped cashews and almonds. Serve hot.", instructionOriginal: "Thodi si elaichi powder aur kate hue kaju-badam daal do. Bas, hamara Dadi style gajar ka halwa tayyar hai. Garam garam parosiye.", startS: 150.0, endS: 198.0, ingredientIds: ["i-05", "i-06", "i-07"], evidenceIds: ["e-0011", "e-0012", "e-0013"], provenance: "spoken_and_visual", checkpoint: { frameId: "f-1580", timestampS: 158.0, caption: "Finished with nuts & cardamom." } },
    ],
    clarifications: [
      { id: "c-01", targetId: "i-03", targetType: "ingredient", question: "The cook said \"thoda sa ghee\" (a little ghee). How much should we record?", status: "open", allowKeepApproximate: true, allowUnknown: true, evidenceIds: ["e-0004", "e-0005"], options: [
        { id: "opt-1", label: "1 teaspoon", quantity: { status: "confirmed", display: "1 tsp", amount: 1, unit: "tsp" } },
        { id: "opt-2", label: "1 tablespoon", quantity: { status: "confirmed", display: "1 tbsp", amount: 1, unit: "tbsp" } },
        { id: "opt-3", label: "2 tablespoons", quantity: { status: "confirmed", display: "2 tbsp", amount: 2, unit: "tbsp" } },
      ]},
      { id: "c-02", targetId: "i-02", targetType: "ingredient", question: "The cook said \"lagbhag do cup\" (about two cups) of milk. Confirm the amount?", status: "open", allowKeepApproximate: true, allowUnknown: true, evidenceIds: ["e-0006", "e-0007"], options: [
        { id: "opt-1", label: "2 cups (confirm)", quantity: { status: "confirmed", display: "2 cups", amount: 2, unit: "cup" } },
        { id: "opt-2", label: "1? cups", quantity: { status: "confirmed", display: "1? cups", amount: 1.5, unit: "cup" } },
      ]},
      { id: "c-03", targetId: "i-04", targetType: "ingredient", question: "Sugar was added \"apne taste ke hisaab se\" (to taste). Keep approximate or set an amount?", status: "open", allowKeepApproximate: true, allowUnknown: true, evidenceIds: ["e-0010"], options: [
        { id: "opt-1", label: "? cup", quantity: { status: "confirmed", display: "? cup", amount: 0.25, unit: "cup" } },
        { id: "opt-2", label: "? cup", quantity: { status: "confirmed", display: "? cup", amount: 0.5, unit: "cup" } },
      ]},
      { id: "c-04", targetId: "i-05", targetType: "ingredient", question: "Cardamom powder was \"thodi si\" (a little). Confirm a pinch or set an amount?", status: "open", allowKeepApproximate: true, allowUnknown: true, evidenceIds: ["e-0011", "e-0012"], options: [
        { id: "opt-1", label: "? teaspoon", quantity: { status: "confirmed", display: "? tsp", amount: 0.25, unit: "tsp" } },
        { id: "opt-2", label: "? teaspoon", quantity: { status: "confirmed", display: "? tsp", amount: 0.5, unit: "tsp" } },
      ]},
      { id: "c-05", targetId: "i-06", targetType: "ingredient", question: "Chopped cashews and almonds were added but no amount was stated. How much?", status: "open", allowKeepApproximate: true, allowUnknown: true, evidenceIds: ["e-0011", "e-0012"], options: [
        { id: "opt-1", label: "2 tablespoons mixed", quantity: { status: "confirmed", display: "2 tbsp (mixed)", amount: 2, unit: "tbsp" } },
        { id: "opt-2", label: "A small handful", quantity: { status: "confirmed", display: "a small handful (~2 tbsp)", amount: 2, unit: "tbsp" } },
      ]},
    ],
  },
  evidence: gajarEvidence,
  utterances: gajarUtterances,
  frames: gajarFrames,
};

export const DEMO_JOBS: DemoJobBundle[] = [
  {
    job: mkJob({ id: "job_gajar_01", status: "NEEDS_REVIEW", createdAt: "2026-12-18T09:50:00Z", updatedAt: "2026-12-18T09:58:00Z", currentRecipeVersion: 1, media: { durationS: 214, videoCodec: "h264", audioCodec: "aac" }, stageProgress: stages({ normalize: "done", transcribe: "done", frames: "done", speech_normalize: "done", vision: "done", align: "done", synthesize: "done", validate: "done" }) }),
    recipe: gajarRecipeV1,
    versions: [{ version: 1, createdAt: "2026-12-18T09:58:00Z", createdBy: "system", changeSummary: "Initial draft generated from demo video evidence." }],
    media: { videoUrl: SAMPLE_VIDEO, frameUrls: Object.fromEntries(gajarFrames.map((f) => [f.id, ""])), expiresAt: "2099-01-01T00:00:00Z" },
    video: { label: "Sample cooking video (demo stand-in)", src: SAMPLE_VIDEO, poster: POSTER_HALWA, kind: "sample", note: "Synthetic demo: a sample video stands in for the original cooking clip. Transcript/timestamps/evidence are realistic demo data, not real AI extraction." },
  },
  {
    job: mkJob({ id: "job_chai_02", status: "READY", createdAt: "2026-12-17T16:20:00Z", updatedAt: "2026-12-17T16:29:00Z", currentRecipeVersion: 1, media: { durationS: 148, videoCodec: "h264", audioCodec: "aac" }, stageProgress: stages({ normalize: "done", transcribe: "done", frames: "done", speech_normalize: "done", vision: "done", align: "done", synthesize: "done", validate: "done" }) }),
    recipe: {
      recipe: {
        id: "recipe_chai_02", jobId: "job_chai_02", version: 1, title: "Masala Chai", language: "hi-en", servings: "2 cups", createdAt: "2026-12-17T16:29:00Z", createdBy: "system", changeSummary: "Initial draft generated from demo video evidence.", hasOpenClarifications: false,
        ingredients: [
          { id: "i-01", name: "Water", quantity: { status: "estimated", display: "about 1 cup", amount: 1, unit: "cup" }, provenance: "visual" },
          { id: "i-02", name: "Milk", quantity: { status: "estimated", display: "about 1 cup", amount: 1, unit: "cup" }, provenance: "visual" },
          { id: "i-03", name: "Tea leaves", quantity: { status: "estimated", display: "2 tsp (spoon size unconfirmed)", amount: 2, unit: "tsp" }, provenance: "spoken_and_visual", notes: "Spoon size not confirmed." },
          { id: "i-04", name: "Sugar", quantity: { status: "estimated", display: "to taste" }, provenance: "spoken" },
          { id: "i-05", name: "Crushed ginger", quantity: { status: "observed", display: "a small piece (thumb-sized)" }, provenance: "visual" },
          { id: "i-06", name: "Cardamom", quantity: { status: "estimated", display: "1-2 pods (lightly crushed)" }, provenance: "visual" },
        ],
        steps: [
          { id: "s-01", order: 1, instructionEn: "Bring water to a boil with crushed ginger and cardamom.", instructionOriginal: "Paani mein adrak aur elaichi daal kar ubalo.", startS: 10, endS: 35, ingredientIds: ["i-01","i-05","i-06"], evidenceIds: ["e-1001"], provenance: "spoken_and_visual" },
          { id: "s-02", order: 2, instructionEn: "Add tea leaves and let it simmer until the color deepens.", instructionOriginal: "Chai patti daalo aur rang aane tak ubalne do.", startS: 36, endS: 60, ingredientIds: ["i-03"], evidenceIds: ["e-1002"], provenance: "spoken_and_visual" },
          { id: "s-03", order: 3, instructionEn: "Pour in milk and sugar, then bring to a gentle boil.", instructionOriginal: "Doodh aur cheeni daal do, phir ek ubaal aane do.", startS: 61, endS: 110, ingredientIds: ["i-02","i-04"], evidenceIds: ["e-1003"], provenance: "spoken_and_visual" },
          { id: "s-04", order: 4, instructionEn: "Strain and serve hot.", instructionOriginal: "Chaan kar garam garam paroso.", startS: 111, endS: 140, ingredientIds: [], evidenceIds: ["e-1004"], provenance: "spoken_and_visual" },
        ],
        clarifications: [],
      },
      evidence: [
        { id: "e-1001", type: "transcript", startS: 10, endS: 20, quoteOriginal: "Paani mein adrak aur elaichi daal kar ubalo.", quoteTranslated: "Boil water with ginger and cardamom.", confidenceLabel: "High", why: "Spoken clearly." },
        { id: "e-1002", type: "transcript", startS: 36, endS: 45, quoteOriginal: "Chai patti daalo aur rang aane tak ubalne do.", quoteTranslated: "Add tea leaves and boil until the color comes.", confidenceLabel: "High", why: "Spoken clearly." },
        { id: "e-1003", type: "frame", startS: 70, endS: 70, observation: "Milk poured into darkening tea (demo observation).", confidenceLabel: "High", why: "Visible action." },
        { id: "e-1004", type: "transcript", startS: 111, endS: 120, quoteOriginal: "Chaan kar garam garam paroso.", quoteTranslated: "Strain and serve hot.", confidenceLabel: "High", why: "Completion cue." },
      ],
      utterances: [
        { id: "u-01", startS: 10, endS: 20, textOriginal: "Paani mein adrak aur elaichi daal kar ubalo.", textTranslated: "Boil water with ginger and cardamom.", confidence: 0.96 },
        { id: "u-02", startS: 36, endS: 45, textOriginal: "Chai patti daalo aur rang aane tak ubalne do.", textTranslated: "Add tea leaves and boil until the color comes.", confidence: 0.95 },
        { id: "u-03", startS: 61, endS: 75, textOriginal: "Doodh aur cheeni daal do, phir ek ubaal aane do.", textTranslated: "Add milk and sugar, then bring to a boil.", confidence: 0.95 },
        { id: "u-04", startS: 111, endS: 120, textOriginal: "Chaan kar garam garam paroso.", textTranslated: "Strain and serve hot.", confidence: 0.98 },
      ],
      frames: [ { id: "f-0700", timestampS: 70, label: "Milk added (demo)" } ],
    },
    versions: [{ version: 1, createdAt: "2026-12-17T16:29:00Z", createdBy: "system", changeSummary: "Initial draft generated from demo video evidence." }],
    media: { videoUrl: SAMPLE_VIDEO, frameUrls: { "f-0700": "" }, expiresAt: "2099-01-01T00:00:00Z" },
    video: { label: "Sample cooking video (demo stand-in)", src: SAMPLE_VIDEO, poster: POSTER_CHAI, kind: "sample", note: "Synthetic demo: sample video stands in for the original clip." },
  },
];

export const STAGE_ORDER: StageName[] = ["normalize","transcribe","frames","speech_normalize","vision","align","synthesize","validate"];
export const STAGE_LABELS: Record<StageName, { label: string; detail: string }> = {
  normalize: { label: "Preparing video", detail: "Checking format and audio." },
  transcribe: { label: "Listening", detail: "Transcribing Hindi/Hinglish speech." },
  frames: { label: "Studying frames", detail: "Extracting key visual moments." },
  speech_normalize: { label: "Understanding words", detail: "Cleaning transcript and units." },
  vision: { label: "Watching actions", detail: "Spotting ingredients and actions." },
  align: { label: "Connecting evidence", detail: "Linking speech to visuals." },
  synthesize: { label: "Assembling recipe", detail: "Drafting steps and ingredients." },
  validate: { label: "Checking evidence", detail: "Flagging uncertainty and gaps." },
};
