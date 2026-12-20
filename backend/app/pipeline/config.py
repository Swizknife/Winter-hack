"""Tuning constants (docs/AI_PIPELINE.md §3). Versioned with the code, not environment variables.

Change one only with an A/B eval report on the dev split.
"""

from __future__ import annotations

PROMPT_VERSION = "v1"

# models (MODEL_STRATEGY §2). Output tokens per call and role, thinking included; MAX_OUTPUT_TOKENS
# is the upper limit for all of them.
MAX_TOKENS = {
    "speech": 16000,
    "agent": 16000,
    "verifier": 8000,
    "vision": 4000,
    "judge": 16000,  # the evaluation only
}

# local models (MODEL_CLIENT=ollama). One context size for every call: Ollama loads the model anew
# when it changes. It holds the question and the answer.
LOCAL_CONTEXT = 12288
LOCAL_MIN_ANSWER = 1024  # a question that leaves less room than this is not asked
LOCAL_TEMPERATURE = 0.1
LOCAL_KEEP_ALIVE = "15m"
WHISPER_BEAM = 5

# speech_normalize (AI_PIPELINE §2.5)
FUZZY_MIN_RATIO = (
    80.0  # rapidfuzz-style ratio for lexicon candidates, and for accepting a correction
)
FUZZY_MIN_CHARS = (
    4  # shorter words match only exactly: at 2-3 letters, ratio 80 is one letter (से ~ सेब)
)
MAX_CANDIDATES_PER_UTTERANCE = 10
MAX_UTTERANCES_PER_CALL = 150  # larger transcripts are split into several calls

# media (AI_PIPELINE §2.1, §2.3, §2.4; INTEGRATION_CONTRACT §9; SECURITY.md rows 9 and 15)
# The md's scale filters fix the *width* (min(1280,iw) and 768). The contract's S3 layout says
# normalized.mp4 is ≤720p and frames are 768 px on the *long edge*. Both agree for landscape video;
# for portrait video the long-edge
# rule is the one that keeps the contract, so it is used.
VIDEO_LONG_EDGE = 1280  # never upscaled
FRAME_LONG_EDGE = 768
JPEG_QSCALE = 3
FFPROBE_TIMEOUT_S = 10.0
FFMPEG_TIMEOUT_S = 600.0  # per ffmpeg run
MIN_DURATION_S = 30.0  # ENVIRONMENT.md (M2's settings); re-checked here, SECURITY.md row 9
MAX_DURATION_S = 300.0
ALLOWED_CONTAINERS = frozenset({"mov", "mp4"})  # ffprobe format_name is "mov,mp4,m4a,3gp,3g2,mj2"
ALLOWED_VIDEO_CODECS = frozenset(
    {"h264", "hevc"}
)  # phone cameras; ProRes / Theora are refused (TESTING.md)
ALLOWED_AUDIO_CODECS = frozenset({"aac", "alac", "mp3", "opus", "pcm_s16le", "pcm_s24le"})

# frames
COARSE_INTERVAL_S = 2.0
SCENE_THRESHOLD = 0.3
MOTION_SAMPLE_FPS = 4.0
MOTION_WIDTH = 320  # optical flow is computed on frames scaled to this width
MOTION_PERCENTILE = 90.0
MOTION_MATCH_S = (
    0.004  # an OpenCV time is matched to the ffmpeg frame within ±4 ms (< half a 120 fps frame)
)
DENSE_INTERVAL_S = 0.5
DENSE_PAD_S = 3.0
BLUR_THRESHOLD = 60.0  # variance of the Laplacian below this → blurry
PHASH_MAX_DISTANCE = 6  # Hamming distance ≤ this within DEDUPE_WINDOW_S → near-duplicate
DEDUPE_WINDOW_S = 1.0
MAX_FRAMES_TOTAL = 240  # ENVIRONMENT.md

# vision (AI_PIPELINE §2.6, MODEL_STRATEGY §5)
ALIGN_PAD_S = 3.0  # a window is [utterance start - pad, utterance end + pad]; also the cluster gap
WIDEN_PAD_S = 6.0  # an empty window is widened once, to this pad
MAX_FRAMES_PER_CALL = 8  # ENVIRONMENT.md default (the stage takes it as a parameter)
VISION_CONCURRENCY = 3  # ENVIRONMENT.md default
SELF_CONSISTENCY_K = (
    3  # ENVIRONMENT.md default: total runs per ambiguous window, the first one included
)
SC_THRESHOLD = 0.6  # the top ingredient below this (after calibration) is re-checked by a vote
MEASURED_UNITS = frozenset(
    {"g", "kg", "ml", "l", "tsp", "tbsp", "cup"}
)  # a picture cannot show these (rule 4)

# align (AI_PIPELINE §2.7). The weights live in alignment/weights.json, which is versioned.
ALIGN_MIN_SCORE = 0.35  # a pair scoring below this is not matched
EMBED_BATCH = 25  # vectors are stored after this many, so a failure repeats at most one batch
EMBED_CONCURRENCY = 4  # Nova takes one text or picture per request
EMBED_DIMENSION = 1024  # 256, 384, 1024 or 3072
EMBED_PURPOSE = "GENERIC_INDEX"  # for both sides of a comparison

# validate (AI_PIPELINE §2.9)
REPAIR_THRESHOLD = 0.30  # more than this share of claims removed or weakened → one repair round
