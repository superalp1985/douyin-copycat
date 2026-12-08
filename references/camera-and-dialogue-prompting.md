# Camera and Dialogue Prompting

Use this reference when reverse-engineering a video's camera language, adapting its shots, writing model prompts, or diagnosing unwanted camera turns and dialogue overlap.

## Source-of-Truth Order

For a remake, use this order:

1. The source video's observed shots and motion.
2. The user's explicit direction.
3. The selected model's current official prompt and API documentation.
4. General cinematography practice.
5. New creative choices only where the first four leave a real gap.

Do not invent a camera move to make a shot sound more cinematic. Small changes are allowed only when needed for the replacement product, format, continuity, or a verified model constraint. Record each change as `source -> adaptation -> reason`.

## Measure the Source Shot

Create one camera record per source shot. Review the cut's first, middle, and last frames; sample more densely when motion changes or the subject turns. Record evidence timestamps and confidence.

| Field | Record |
|---|---|
| Source identity | Shot ID, in/out time, cut or transition |
| Starting view | Shot size, camera height/angle, subject position and facing |
| Camera behavior | Locked, pan, tilt, roll, physical push/pull, lateral track, follow, arc/orbit, or a clearly observed combination |
| Motion path | Direction, target, relative pace, acceleration/deceleration, and any hold |
| Ending view | Shot size, framing, subject position and facing |
| Screen continuity | Subject travel direction, eyeline, left/right placement, and whether the camera crosses the established action axis |
| Subject blocking | Body turn, head turn, step, hand action; keep separate from camera motion |
| Evidence | Frame/time observations, confidence, and unresolved ambiguity |
| Allowed adaptation | What may change for the new product/person and why |

Use numeric distance, angle, speed, or lens values only when measured or explicitly supplied. Do not turn a visual guess into a precise camera specification. If the image alone cannot distinguish an optical zoom from a physical camera move, record `zoom/push uncertain` and describe the visible framing change rather than asserting a mechanism.

## Physical and Continuity Boundaries

- A pan or tilt rotates the view from a substantially fixed camera position. A dolly or tracking move translates the camera through space and can change foreground/background parallax. An optical zoom changes focal length without the same camera translation. Do not use these terms interchangeably.
- Separate the camera path from the performer's path. For example, `camera pulls back; presenter remains facing the lens` is not the same action as `presenter turns away`.
- Preserve the source's axis, eyelines, screen direction, and subject orientation unless the source visibly changes them or the user authorizes a change. The 180-degree line is a continuity reference, not an absolute ban on a motivated crossing.
- Use one primary camera idea per shot as a stability heuristic. If the source visibly uses a compound move, preserve its ordered phases instead of simplifying it into an invented move.
- A shot needs a visible start state, the observed movement, and its end state. Avoid contradictory pairs such as `locked camera` plus `dolly out`, or `face camera throughout` plus `turn away`.
- Derive the shot's function from evidence (reveal, follow, demonstrate, isolate detail, or hold). Do not add a dramatic camera rationale unsupported by the source.

## Camera Reference Assignment

When the selected model and provider permit video references, the original video may be assigned the limited role of camera / shot-language reference. State exactly what to inherit: shot order, framing progression, camera position and path, direction, pace, subject facing, and screen direction. State what must not transfer: source person's identity, product, brand, wardrobe, text, audio, or any scene element not intentionally reused.

If provider rules or reference controls do not permit this role, do not upload a prohibited source or assume the model can isolate camera motion. Use the measured camera record in text and approved visual references instead. Only create a proxy or neutralized reference if that route is actually supported and authorized.

## Prompt Shape

For each shot, compile this order:

1. Reference role and invariants.
2. A broad approximate time interval / phase, starting composition, and subject orientation; do not prescribe frame-accurate shot cut timestamps.
3. Camera path and speed pattern, separate from subject blocking.
4. Visible subject action and resulting state.
5. Ending composition and continuity into the next shot.
6. Dialogue / audio beat and scoped negative constraints.

Provider-neutral example:

```text
Video 1 supplies only the source camera path and shot rhythm; do not transfer its performer, clothing, product, brand, text, audio, or unrelated scene details. Image 1 defines the replacement presenter.

Shot 1, opening beat: Begin with the presenter front-facing in a medium view. The camera alone makes the same gradual pull-back seen in Video 1, ending on a full-body view. The presenter stays facing the lens; no turn or reverse angle. Preserve the source screen direction and background-to-subject framing relationship.
```

If the model or provider uses different asset tags, compile this role description to that exact syntax using current official documentation. Do not rely on unverified tag spelling.

## Dialogue Order and Soft Time Windows

Keep role assignment and sequence explicit while allowing natural performance timing.

| Property | Prompt treatment |
|---|---|
| Speaker identity and order | Hard constraint: name each speaker on every turn and state the order |
| Exact wording and delivery mode | Hard constraint when the user/script requires it; distinguish on-camera speech from off-screen speech |
| Approximate time window | Soft target, e.g. `roughly 4–8 s`; not a forced in/out edit or word-level timestamp |
| Turn handoff | The next speaker begins after the prior line finishes; add a natural breath/pause |
| Overlap | Forbidden unless the source clearly contains overlapping speakers |
| Segment duration | Keep the whole segment within its authorized duration; fit or revise lines without cutting speech |

Do not schedule a new line to start at the exact timestamp where the previous line is expected to end. If a line is too long for its beat, widen the soft window or revise the line before generation. Keep the turns in the same broad section of the clip; do not let a line drift into a later scene or segment. Treat generated timestamps as approximate until the finished audio is reviewed.

Use broad time intervals for both shot beats and dialogue placement. Do not put exact second- or frame-level shot cuts in generation prompts. Keep precise measured source timestamps in the analysis evidence only. For dialogue, keep speaker order, identity, and wording explicit while treating its interval as a soft window, not a forced in/out edit. Check the selected model's current official guide; do not assume timing behavior transfers across model versions or providers.

## Preflight and Review

Before submitting a prompt:

- Can every camera move be traced to a source observation or an explicitly approved adaptation?
- Are starting composition, camera movement, body movement, and subject facing written as separate facts?
- Is the path physically coherent, and is the camera mechanism named only when evidence supports it?
- Does each instruction preserve the source's screen direction and axis behavior?
- Are any pair of instructions contradictory?
- Are shot beats expressed as broad intervals rather than exact cut timestamps?
- Are speakers and dialogue turns ordered, individually named, and assigned soft windows with room to finish?

After generation, compare the actual result against the same source shot records. Fail the segment for an unsupported back turn, reversed direction, unrequested camera move, incomplete line, wrong speaker, or unintended dialogue overlap. Identify the failing shot/turn and regenerate only that affected segment.

## Research Sources

Research checked 2026-12-03. Treat the active provider's current official documentation as the authority for model behavior; open-source skills are references, not guarantees.

- BytePlus, [Seedance 2.0 Prompt Guide](https://docs.byteplus.com/en/docs/modelark/seedance-2-0-prompt-guide): supports camera-motion video references, recommends chronological shot order, says exact timing can be unstable, and recommends keeping a shot to one camera-movement type where possible.
- ByteDance, [AgentKit Samples: Viral Creative Rewrite Skill](https://github.com/bytedance/agentkit-samples/tree/main/skills/byted-bp-seedance-viral-creative-rewrite-skill), Apache-2.0: useful same-task pattern for retaining template shot order/camera language and writing natural generation beats rather than frame-accurate micro-shots.
- mqrox, [Seedance 2.0 Prompt Skill](https://github.com/mqrox/seedance-2.0-prompt-skill), MIT: useful asset-role separation, explicit transfer / do-not-transfer rules, chronological shot blocks, and prompt linting ideas. It is community guidance, not provider authority.
- BytePlus, [ark-director](https://github.com/byteplus-sa/ark-director): its workspace describes a useful spatial/temporal preflight (start state, travel axis, subject order, boundary behavior, end state). The repository describes itself as an internal workspace; do not copy its code or prose into this skill.
- Oklahoma State University, [Cinematography](https://open.library.okstate.edu/introfilmtv/part/cinematography/) and [Editing](https://open.library.okstate.edu/introfilmtv/part/editing/): reference for camera movement distinctions and screen-direction continuity.
