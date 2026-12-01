# 标准 Prompt 模板库（全绿实测校验版）

> **铁律**：本文件每一条模板均已对齐 `v4.0` 统一规范（无 `8K / masterpiece / 35mm` 跨模型违禁词、无 `never locked off` 假阳性陷阱、无超字数膨胀），并**直接通过自家确定性检查器（0 Error / 0 矛盾）**。

---

## 1. Seedance 2.5 标准单镜头（中英皆可，≤4,500 字符）

```text
Duration: 10 seconds. Aspect ratio: 9:16. One continuous shot.

STYLE
Photorealistic live-action contemporary urban drama, natural film grain, grounded color palette, not 3D render, not cartoon.

LIGHTING
Cool blue-hour ambient daylight from frame-left as 3:1 soft key, warm tungsten glow from a convenience store window frame-right as practical rim light, fine rain mist in the air.

SCENE CONTEXT
Rain-wet narrow city street at dusk outside a small convenience store, damp asphalt reflecting warm window light and distant streetlights, parked bicycles along the curb.

ACTIVE REFERENCES
<<<red_girl>>> — slim East Asian woman in her mid-20s, short straight dark hair tucked behind one ear, natural skin texture, wearing a faded dark-red knit cardigan over a white cotton tee, charcoal trousers, worn white sneakers. Complete visible person; do not inherit reference background or pose.

OPTICS
47° medium framing with natural shallow depth of field, rectilinear straight verticals, no fisheye, one lens locked.

CAMERA
Handheld at chest height, slow push-in toward <<<red_girl>>> to tighten intimacy as she notices someone down the street, never mounted on a tripod. All left/right = FROM CAMERA.

ACTION TIMING
0.0s–4.0s — First frame is occupied: <<<red_girl>>> stands under the awning holding a folded umbrella, fingers resting on the wet handle, breath faintly visible in cool air.
4.0s–7.5s — Hearing footsteps from frame-left, her eyes shift left first, then her chin turns thirty degrees toward the alley mouth.
7.5s–10.0s — Her shoulders drop slightly in quiet relief, holding her gaze off-camera left to the final frame.

PHYSICS
Rain drips off the awning edge with real gravity, wet asphalt shows crisp contact shadows, nothing floats, hands fully formed, natural 180-degree shutter cadence.

AUDIO
Diegetic sound only, no music: steady light rain on metal awning, distant tires on wet pavement, soft footsteps approaching from frame-left, quiet exhale.

NEGATIVE
no music, no subtitles, no on-screen text, no watermark, no 3D render, no identity drift, no one looks into the lens, no slow motion.
```

---

## 2. 短剧多镜头批次头（供 `continuity_check.py` 与 `compile_manifest.py` 解析）

```text
# shot 1 / 2 | 场 1 便利店门口 | 衔接: —
# start state: <<<red_girl_v1>>> 站在屋檐下握着折叠伞
# end state: <<<red_girl_v1>>> 弯腰从积水边捡起一张淋湿的纸条
# end continuity: {"prop.note.holder": "red_girl", "voice.red_girl": "voice_cn_calm_01"}
Duration: 10 seconds. Aspect ratio: 9:16. One continuous shot.
STYLE
Photorealistic live-action urban drama, natural film texture, not 3D render.
LIGHTING
Cool dusk overcast 3:1 key with warm convenience-store window rim light, fine rain mist.
SCENE CONTEXT
Outside a neighbourhood convenience store on a rain-wet street at dusk.
ACTIVE REFERENCES
<<<red_girl_v1>>> — complete visible person from char_demo_red_girl_v1.
OPTICS
47° medium shot, rectilinear, no fisheye, lens locked.
CAMERA
Handheld at eye level, gentle follow down as she crouches. All left/right = FROM CAMERA.
ACTION TIMING
0.0s–5.0s — First frame is occupied: <<<red_girl_v1>>> spots a folded paper note by the curb puddle.
5.0s–10.0s — She crouches, picks up the wet note with her right hand, holding it open at waist height.
PHYSICS
Wet paper bends under fingers, real water ripples, nothing floats, hands fully formed, natural 180-degree shutter cadence.
AUDIO
Diegetic sound only, no music: light rain, cloth rustle, damp paper unfolding.
NEGATIVE
no music, no subtitles, no on-screen text, no watermark, no 3D render, no identity drift, characters identical across every cut, no one looks into the lens.

# shot 2 / 2 | 场 1 便利店门口 | 衔接: 延续 from shot 1
# start state: <<<red_girl_v1>>> 蹲在积水边右手展开淋湿的纸条
# end state: <<<red_girl_v1>>> 站起身抬头望向巷口灯光
# start continuity: {"prop.note.holder": "red_girl", "voice.red_girl": "voice_cn_calm_01"}
Duration: 8 seconds. Aspect ratio: 9:16. One continuous shot.
STYLE
Photorealistic live-action urban drama, natural film texture, not 3D render.
LIGHTING
Cool dusk overcast 3:1 key with warm convenience-store window rim light, fine rain mist.
SCENE CONTEXT
Same rain-wet convenience store entrance, looking toward the alley mouth.
ACTIVE REFERENCES
<<<red_girl_v1>>> — complete visible person from char_demo_red_girl_v1.
OPTICS
29° close-up, rectilinear, no fisheye, lens locked.
CAMERA
Handheld close-up, slow tilt up following her rise from the wet note to her eyes. All left/right = FROM CAMERA.
ACTION TIMING
0.0s–4.0s — First frame is occupied: <<<red_girl_v1>>> reads the wet note in her right hand, blinks once, breath catching.
4.0s–8.0s — She rises smoothly and looks up toward the warm streetlight at the alley mouth, holding stillness to the end.
PHYSICS
Water droplets slide down her sleeve, nothing floats, hands fully formed, natural 180-degree shutter cadence.
AUDIO
Diegetic sound only, no music: soft rain, faint streetlight hum, one quiet breath.
NEGATIVE
no music, no subtitles, no on-screen text, no watermark, no 3D render, no identity drift, characters identical across every cut, no one looks into the lens.
```

---

## 3. Gemini Omni 1.2 Flash 方言模板（`omni_check.py` 默认全绿）

> 分辨率（`360p/720p/1080p/4k`）、画幅与会话续写走 `omni_jobs.json` API 参数，不污染正文。

```text
Duration: 12s. 9:16. Single continuous shot, no scene cuts.
Medium close-up at eye level with natural shallow depth of field, handheld camera gently pushing in. A slim East Asian woman in her mid-20s with short straight dark hair, wearing a faded dark-red knit cardigan over a white tee, stands under a rain-wet convenience store awning at dusk. Cool overcast daylight from the left meets warm tungsten window light from the right, fine rain mist in the air. [0-4s] She looks down at a damp folded note in her hand. [4-8s] Hearing footsteps off-screen left, she lifts her eyes and turns toward the alley. [8-12s] She whispers calmly: 你终于来了。 Steady light rain, distant wet traffic, soft footsteps.
No music.
No subtitles.
No on-screen text or watermarks.
```

---

## 4. MiniMax H3 Ref2VA 六段官方模板（`h3_check.py` 全绿）

```text
subject_definitions:
<Subject 1>: The East Asian woman in her mid-20s from <Picture 1>, slim build, short straight dark hair tucked behind one ear, wearing a faded dark-red knit cardigan over a white cotton tee and charcoal trousers.

summary:
[reference generation] A quiet rain-dusk urban scene featuring <Subject 1> standing beneath a convenience store awning, reading a damp note before reacting to footsteps and speaking one short line in Mandarin.

retention_analysis:
<Subject 1>: fully_preserved across the entire clip from <Picture 1>, keeping exact facial features, hairstyle, proportions, and dark-red knit cardigan over white tee while adapting lighting and pose to the rainy dusk scene.

detailed_description:
Live-action contemporary urban realism with natural film grain, cool blue-hour key light from the left, and warm tungsten rim light spilling from the convenience store window on the right. [Shot 1] A medium close-up handheld camera at eye level moves with a slow push in at slow speed toward <Subject 1>, who stands alone under the wet metal awning holding a folded damp paper note. Fine drizzle falls past dark wet asphalt and parked bicycles in the background. For the first three seconds she looks down at the damp paper, her fingers gently holding the crease as cool breath rises faintly in the air. Hearing footsteps approach from off-screen left, her gaze lifts first, followed by a calm turn of her head toward the left edge of frame. Her shoulders soften with quiet relief and the young woman with a low, steady voice (S1) says: <d>[Chinese] 你终于来了。</d> She holds her gaze off-screen left until the final frame. She is the only person visible in frame and the sole speaker; clean, natural footage with no on-screen text, subtitles, captions, or watermarks.

overall_soundscape:
Steady light rain tapping on the metal awning, distant tires rolling across wet asphalt, soft approaching footsteps from off-screen left, subtle rustle of damp paper, and natural Mandarin speech from (S1).

non_diegetic_music:
No non-diegetic background music; only natural diegetic ambience and speech.
```
