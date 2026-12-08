# Video Model Routing

Use this reference when asking the user to select a video model or preparing paid generation with Seedance 2.0 Mini, Seedance 2.5, or Kling 4.0.

## Provider Options

| Route | Use |
|---|---|
| **Seedance 2.0 Mini through Volcengine Ark (first recommendation)** | Offer first. Use the user's Volcengine Ark credential, never a DreamTo or other provider credential |
| Seedance 2.5 through the configured API | Select when the user wants Seedance 2.5 and its configured API is available |
| Kling 4.0 through Kling AI Open Platform API | Select when the user wants Kling 4.0 and a valid local Kling API credential is available |

Do not silently switch routes. If the selected provider lacks the required duration, reference mode, native audio, or budget, explain the gap and ask the user to choose.

## Startup Question

Ask one concise question listing the routes in this order: Seedance 2.0 Mini through Volcengine Ark (recommended), Seedance 2.5 through the configured API, or Kling 4.0 through the Kling AI Open Platform API. Confirm the selected provider, its local credential-file path, and the user's paid-generation authorization before submitting any paid task. Never reuse a credential across providers unless the provider explicitly documents that credential as shared.

## Seedance 2.0 Mini through Volcengine Ark

Use the local Volcengine Ark API key supplied for this provider. Never send it to DreamTo or another proxy. Check the current official Ark documentation before every first daily run for the selected model's model ID, endpoint, duration, reference-video/image input shape, native-audio controls, aspect ratio, and resolution; do not rely on another Seedance version or provider's parameters.

The Ark video-generation API uses asynchronous task creation and query operations. Save only non-secret task metadata and sanitized errors. If a create call times out ambiguously, query for an existing task before retrying to avoid duplicate charges.

For continuation generations, verify from the live model contract that the reference-video field accepts the prepared clip and that the exact final 22 frames can be preserved. Pass the exact prior tail frame as a separate image reference as well. Ark's Seedance 2.0 modes distinguish strict first-frame generation from full multimodal reference; when the task uses both an image and video reference, use the multimodal-reference mode and describe the image as the required opening composition rather than claiming a strict first-frame parameter. Verify the actual generated first frame against that image. If a user requires guaranteed pixel-identical first-frame locking and the live provider contract makes it mutually exclusive with video reference, stop and report the limitation instead of dropping either required reference.

Assign separate, explicitly different native-audio voice descriptions to every speaking role, including off-screen dialogue and narration. Inspect generated audio before continuing; a merged / indistinguishable voice identity fails the segment gate.

## Kling AI Open Platform API

Use the Kling credential saved in a local file. Read it only when making the request; never print, commit, or copy it into task artifacts. The tested API host and asynchronous task endpoints are:

```text
Base URL: https://api-singapore.klingai.com
Create:   POST /omni-video/kling-4.0
Query:    GET /tasks?task_ids={task_id}
```

Authenticate with the provider's Bearer credential. Submit the prompt and only the reference media supported by the current official contract. A validated request shape used `contents` entries for a prompt and a reference image, plus `settings` for duration, resolution, aspect ratio, and native audio. Check the current official documentation before relying on optional fields or extending this schema.

The API is asynchronous. A successful create response returns a task ID; poll that task ID until it reaches a terminal state, then inspect its output type, URL, and actual duration. Treat the response body's `code` as authoritative, not HTTP status alone. If a create request times out or returns an ambiguous error, query for the existing task before submitting again to avoid duplicate charges. Keep signed result URLs out of logs and user-facing status files.

### Runtime Verification

Before a paid request:

1. Confirm the local credential file is readable without exposing its contents.
2. Check current documentation for the selected provider/model's supported duration, aspect ratio, resolution, native audio, reference-media fields, and billing estimate.
3. Confirm the request fits the user's approved budget and that the provided reference URL is accessible to the API.
4. Use a unique external task ID for the intended generation and record only non-secret task metadata.
5. Poll the returned task ID; do not infer success from task creation alone.

Do not silently switch providers. If the selected provider lacks a required feature or exceeds the user's authorized budget, explain the gap and ask the user to choose.
