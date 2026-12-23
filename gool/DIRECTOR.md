# GOOL AI STUDIO — local AI director

On Windows, update the existing `gool/studio` checkout, close the old backend
and frontend, run `start.bat`, then open http://127.0.0.1:5173 if needed.
The new default tab is **ИИ-режиссёр**. All old tabs remain available.

## One-time setup (no model downloads)

- Keep the existing approved presenter voice in `assets/presenter/voice.wav`
  and its exact transcript in `voice.txt`. The old presenter interface still
  manages these files.
- Upload an approved **single scene image containing both characters** as
  the studio reference. Optionally upload separate Sergey and Valera PNG/JPG
  references for solo close-ups. The app stores the images locally and uses
  them for Kontext edits.
- Upload a distinct 3–120-second PCM WAV for Valera, with its exact transcript.
  The installed Qwen Base model clones a supplied reference; it does not invent
  a reliably distinct voice automatically. Use an existing suitable Valera
  recording if one is available. The app does not silently use Sergey's voice.
- The previous successful **audio-conditioned** ComfyUI API export must exist
  locally at `D:\GOOL-STUDIO\LTX-presenter-api.json`. The graph from the old
  two-shot preview is reused; a silent I2V or UI-format workflow is rejected.
  The model choices must match the five installed 8 GB LTX files.
- The existing Qwen presenter venv/model, Ollama
  `gemma3:4b`, ComfyUI and FFmpeg are required. Missing components are reported
  instead of downloaded. The old optional presenter installer is now explicit:
  `start.bat --setup-presenter` (not needed for a working installation).

## Workflow

Write a request or paste dialogue. Choose 5–60 seconds. Click **Новый план**
to review the structured output or enable **Сразу рендерить**. Revise plans
with **Уточнить план**, then click **Создать видео по плану**. A retry creates
a new output directory; previous releases are left unchanged.

Gemma runs on CPU and releases its model after planning. Qwen voice cloning
runs in a separate process, once for all dialogue, then exits. When installed, FLUX Kontext
creates distinct frames using approved references. Without Kontext the director
automatically passes approved speaker images or the joint studio frame to LTX.
This preserves the original starting pose and props and can limit motion.
The job log identifies the selected image for each shot. In Kontext mode, ComfyUI frees its model
cache before LTX. The director launches ComfyUI on loopback 8189 if needed,
using dynamic VRAM and BF16 VAE; the existing guarded audio VAE dtype patch
is applied only before starting its own server. Existing queues are never
interrupted. If another Studio job is active the request is rejected or the
old queue waits. Do not start another manual ComfyUI render during production.

The LTX graph uses its existing validated model choices and duration input,
with explicit width/height literals reduced if the installed export exposes
them. The final normalized video is 768x448, 24 fps with the original cloned
dialogue and no fixed silence inserted between lines. The template's internal
resolution can still be higher depending on its links. Actual episode duration
is determined by generated speech, not a guaranteed exact target; a line over
10 seconds is rejected before video rendering. Rendering may take minutes per
shot on the 4060 Laptop GPU. Identity consistency, natural motion and lip sync
are model outputs, not guaranteed by orchestration.

Job state, per-shot graphs' prompt IDs, errors, local references and intermediate
files stay in `assets/director/` and `outputs/director_<id>/`. The final file
is `final.mp4`. No personal assets are committed. A disconnected/restarted
backend reports an interrupted job rather than assuming success. A pending
external ComfyUI queue is not automatically cancelled. Review the saved logs
and clear/wait for the external queue before retrying.

## Validation

`python -m unittest gool.test_director gool.test_presenter_preview -v`

Tests use synthetic data, mock neural model calls and execute real FFmpeg
encoding/mux/concat. They do not exercise actual CUDA, the user's local graph,
Ollama inference, Qwen voice clone, or LTX image quality. Run a 10-second
two-host pilot on the laptop before attempting 60 seconds. FLUX Kontext
dev weights have non-commercial licensing; consider this before monetization.

## Continuity update — Звёзды с Сергеем

- Default **Stable** mode retains the proven audio-conditioned graph. Planning,
  FLUX and LTX specify the exact visible cast (solo or two hosts), no extras,
  unchanged wardrobe and studio. The old generators remain available under
  **Прежние инструменты**, including the old voice management.
- **Ingredients (experimental)** uses a separate character-reference sheet,
  repeated through the video guide, plus the approved opening frame and the
  existing audio latent. It uses a single distilled pass, so quality and memory
  use can differ from the original two-stage workflow. It requires the official
  IC-LoRA node pack already present in the local ComfyUI or installed manually,
  separate single-character reference images, and the 1.31 GB official adapter.
  No model is downloaded by opening the Studio or by selecting the mode.
  The graph is rejected if the old sound path cannot be identified, the
  model loaders are incompatible, or required ComfyUI nodes are missing.
- Optional download from the repository root, using the Studio Python:
  `python -m installer.setup_ingredients`. Accept the
  [model terms](https://huggingface.co/Lightricks/LTX-2.5-22b-IC-LoRA-Ingredients)
  and authenticate via Hugging Face first if required. The script checks
  remote size/revision and asks before downloading the single weight.
  Manual location: `app/runtime/comfyui/models/loras/ltx-2.5-22b-ic-lora-ingredients-0.9.safetensors`.
  Compatibility of the quantized W4A8 model, local nodes, audio synchronization,
  short clips (training bucket 121 frames), and 8 GB VRAM remains to be tested
  on the laptop. Start with the existing Stable mode or a short pilot.
- Per-shot risk hints flag complex camera motion, prop contact and two hosts.
  Optional Gemma vision inspection uses CPU, three sampled video frames and
  approved references. Suggestions are saved in `quality.json`, not treated
  as ground truth. If Gemma is unavailable, the inspection is skipped and
  the video still assembles.
- A completed episode can be reconstructed by selecting **Переснять только
  эту сцену**. The chosen clip is regenerated with a new seed when supported,
  and the other original clips, WAVs and opening frames are copied as-is.
  The new episode has its own output folder; the old release is untouched.
  No voice cloning or FLUX rerender is required for this operation. Review the
  original and alternative manually; if the starting frame itself is bad,
  regenerate it in the storyboard instead. No videos, model weights, or
  personal references are automatically deleted.

Implementation follows the documented IC-LoRA Ingredients single-stage pattern
(Lightricks example workflow and MIT OpenField Cast graph), adapted to GOOL's
existing audio workflow rather than using a silent or generated-audio graph.

### Full GOOL Ingredients reference sheet

Upload the composite using **Загрузить полный референсный лист** in the
Ingredients section. Keep the existing approved studio and individual reference
pictures unchanged. The master has Sergey on the upper left and Valera on the
upper right (upper ~45% of the image); the lower row contains the empty studio
and props. Single-host shots use only that host's upper panel plus the bottom row.
The complete sheet is saved locally as `assets/director/ingredients.png`.
The actual guide is resized to 768×448 on black, saved with the release, and
repeated through the generation. With the full master, the independent official
guide-only pattern replaces the potentially inconsistent FLUX starting-frame
conditioning. The guide is never rendered as the opening frame. Other modes
are unchanged. A retake can use the newly uploaded master without changing the
original release. Ingredients is padded to at least 5 seconds (121 frames) and
the final clip is trimmed back to the original speech length; actual W4A8 and
lip sync still require validation on the laptop.

### Quick quality comparison

The **Тест · Сергей** and **Тест · Валера** buttons start a fixed one-shot
dialogue test without Gemma planning or FLUX. Choose the test engine:
- **Ingredients + исходный кадр** (default): use the exact approved individual
  reference as the initial image, with strength 1.0, plus the master cast guide.
- **Stable LTX · исходный кадр**: the existing audio-driven LTX graph, anchored
  to the same individual image, without Ingredients.
- **Ingredients · только лист**: the previous master-only experiment.

All modes use the selected voice, original image preview, a minimum 5-second
generation bucket, a fixed video seed, and no camera moves. Qwen synthesis
can still vary. Test exports preserve the engine's native dimensions and
use CRF 16 instead of resizing to the production 768×448. Each attempt has
its own release; save the MP4 before switching modes. Stable does not need
the Ingredients adapter. No new weights are downloaded. The combination of
an exact image anchor with the reference guide is experimental; judge it
against Stable on the real hardware before enabling it for full episodes.
Production and retakes retain the existing graph and dimensions.

### Experimental two-stage detail pilot

After the anchored single-stage pilot succeeds, select **Ingredients + кадр +
детализация x2 (тест)**. This retains the exact same first stage and adds
the installed LTX-2.5 spatial latent upscaler and a three-step refinement
pass using the unpatched distilled transformer, cropped guide conditioning,
and the original fixed speech latent. Modeled after the official
[LTX-2.5 two-stage Union-Control workflow](https://github.com/Lightricks/ComfyUI-LTXVideo/blob/master/example_workflows/2.5/LTX-2.5_ICLoRA_Union_Control_Distilled.json),
not a published Ingredients-specific two-stage workflow. Target output:
1536×896 from 768×448. No new weights; higher memory use and longer rendering.
Actual quality, memory fit and compatibility remain to be tested on RTX 4060
Laptop 8 GB. Single-stage pilots and ordinary full releases are unchanged.
The exact submitted ComfyUI graphs are also saved locally as
`*-graph.json` in the release folder for troubleshooting.
