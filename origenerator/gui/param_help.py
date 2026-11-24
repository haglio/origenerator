from __future__ import annotations

from origenerator.model_titles import model_help, model_title, trained_sentence
from origenerator.one_look import looking_once
from origenerator.setting_advice import good_range_text
from origenerator.workflows.base import ParamDef
from origenerator.workflows.lora_rows import LORA_KEYS, strength_key_of
from origenerator.workflows.wan_experts import FIRST_PASS_LORA_KEYS, SECOND_PASS_LORA_KEYS

_COMPOSITION_FOCUS = (
    "How the steps split between composition (the layout, the poses and, in a video, "
    "the motion) and fine detail. Higher keeps the result noisy for longer, so more "
    "of the steps decide composition; lower gives more of them to texture and detail."
)
_LORA = (
    "A LoRA trained for a specific look or subject, applied to the model and "
    "to the prompts. \"None\" leaves the model unmodified."
)
_LORA_STRENGTH = (
    "How hard the LoRA pulls. 1.0 is its intended strength; much weaker and "
    "it barely shows, much stronger and it tends to take over the result."
)
_FIRST_PASS_LORA = (
    "A LoRA trained for a specific look or subject, applied to the first "
    "pass (high noise). \"None\" leaves the model unmodified."
)
_SECOND_PASS_LORA = (
    "A LoRA trained for a specific look or subject, applied to the second "
    "pass (low noise). \"None\" leaves the model unmodified."
)
_FIRST_PASS_LORA_STRENGTH = (
    "How hard the first pass's LoRA (high noise) pulls. 1.0 is its intended "
    "strength; much weaker and it barely shows, much stronger and it tends to "
    "take over the result."
)
_SECOND_PASS_LORA_STRENGTH = (
    "How hard the second pass's LoRA (low noise) pulls. 1.0 is its intended "
    "strength; much weaker and it barely shows, much stronger and it tends to "
    "take over the result."
)

MORE_THAN_ONE_BOX = (
    "This prompt runs to more than one box, which changes how it is read:\n"
    "• Each box is read on its own. Words in one box are never read together with "
    "words in another, so each box should make sense by itself, and a phrase split "
    "between two boxes loses its meaning.\n"
    "• On SDXL, the overall sense of the image comes from the first box alone, so "
    "the first box counts for more than the rest.\n"
    "• Every word in every box shares the model's attention, so each box added makes "
    "every word count for a little less, the first box's included.\n"
    "• One box is the most reliable. When you need a second, put what matters most "
    "in the first."
)

PARAM_HELP: dict[str, str] = {
    "positive_prompt": (
        "What you want to see. Comma-separated phrases work best; the earlier a "
        "phrase appears, the more weight it tends to carry. A video can tell a "
        "story: add a scene and each runs for its own length, starting on the "
        "last frame of the one before."
    ),
    "scene_frames": (
        "How long each scene of the story runs, at the rate the model paces "
        "motion. Every scene after the first starts on the last frame of the one "
        "before it, so the video is the scenes end to end."
    ),
    "scene_lines": (
        "What she says in this scene, spoken in the voice set under Audio. A "
        "scene with lines renders on the speaking model, and her speaking is all "
        "that happens in it — its prompts go unused, so a scene is one or the "
        "other. Words past the scene's end are cut; a scene left blank renders "
        "as it always has, prompts and soundtrack and all."
    ),
    "voice": (
        "Whose voice speaks the lines: one of the speech model's preset speakers, "
        "the same voice every run, or Custom voice, a recording of your own named "
        "in the Voice sample field that appears."
    ),
    "voice_sample": (
        "A recording, five to fifteen seconds of one clean voice, for the lines to "
        "be spoken in a copy of that voice. Browse to the file."
    ),
    "voice_sample_text": (
        "The words the Voice sample says, exactly. With them the copy carries the "
        "recording's manner as well as its timbre; without them only the timbre."
    ),
    "unet_s2v": (
        "The model a scene with lines renders on, in place of the two pass "
        "models; it hears her lines and moves her lips to them."
    ),
    "negative_prompt": (
        "What you want kept out — artifacts, styles, body parts you keep getting "
        "by accident. Leaving it empty is fine. In a story each scene keeps out "
        "its own, and a new scene starts with the one before it."
    ),
    "input_image": (
        "The image this run is built from: the start frame for a video. Drop an "
        "image from the gallery on it, click it to browse to any file, or copy an "
        "item's name and right-click it to paste it."
    ),
    "video": (
        "The video of the library whose moves the person in the image performs: "
        "the person's pose is read off every frame and performed, the video's "
        "audio rides along, and its script becomes the result's. The run is "
        "shaped like this video, with the image fitted into that shape. Drop a "
        "video from the gallery on it, click it to browse to one of the library's, "
        "or copy an item's name and right-click it to paste it."
    ),
    "video_start": (
        "How many seconds into that video the run starts; Duration says how much "
        "of it is performed from there, and a video that ends sooner ends the run."
    ),

    "seed": (
        "The starting noise. The same seed with the same settings reproduces the "
        "same image exactly; Random draws a fresh one on every Generate."
    ),
    "noise_seed": (
        "The starting noise for the first pass (high noise), which settles the "
        "composition. Random draws a fresh one on every Generate."
    ),
    "audio_seed": (
        "The starting noise for the generated audio, separate from the video's "
        "seed — re-roll it to get a different take of the same scene's audio."
    ),

    "checkpoint": (
        "The model that does the generating. It sets the look more than any other "
        "setting here — style, anatomy, what the prompt words mean to it."
    ),
    "unet": "The model file this run generates with.",
    "unet_high": (
        "The model for the first pass (high noise), which draws where things "
        "are and how they move. The second pass finishes the detail."
    ),
    "unet_low": (
        "The model for the second pass (low noise), which finishes the detail "
        "on what the first pass drew."
    ),
    "upscale_model": (
        "The enlarger the enhancement runs first (an ESRGAN-family model), which "
        "rebuilds edges rather than stretching them."
    ),

    **dict.fromkeys(LORA_KEYS, _LORA),
    **{strength_key_of(key): _LORA_STRENGTH for key in LORA_KEYS},
    **dict.fromkeys(FIRST_PASS_LORA_KEYS, _FIRST_PASS_LORA),
    **{strength_key_of(key): _FIRST_PASS_LORA_STRENGTH for key in FIRST_PASS_LORA_KEYS},
    **dict.fromkeys(SECOND_PASS_LORA_KEYS, _SECOND_PASS_LORA),
    **{strength_key_of(key): _SECOND_PASS_LORA_STRENGTH for key in SECOND_PASS_LORA_KEYS},

    "steps": (
        "How many times the model goes over the result, refining it. More steps "
        "means more settled detail and a longer wait, with little gain once the "
        "result has stopped changing."
    ),
    "cfg": (
        "How strictly the model obeys the prompt (the CFG scale underneath). Too low "
        "drifts off it; too high burns contrast and flattens detail. At 1 the Negative "
        "prompt is ignored; any lower and it works backwards."
    ),
    "cfg_high": (
        "Prompt strength for the first pass (high noise; the CFG scale underneath), "
        "where the motion is settled. A LoRA's author often publishes a different "
        "number for each pass; where they publish one, put it in both. At 1 this pass "
        "ignores the Negative prompt; any lower and it works backwards."
    ),
    "cfg_low": (
        "Prompt strength for the second pass (low noise; the CFG scale underneath), "
        "where the texture is settled. At 1 this pass ignores the Negative prompt; "
        "any lower and it works backwards."
    ),
    "split_step": (
        "The step where the first pass (high noise) hands over to the second (low "
        "noise; the split step). The first pass settles the layout and the motion and "
        "the second refines the detail; the two models are built to switch at one "
        "noise level, and Composition focus decides which step reaches it, a lower "
        "focus sooner and a higher one later. Hand over later (a bigger number) when "
        "the motion comes out weak or the layout wanders, and earlier when the detail "
        "comes out soft or smeared."
    ),
    "guidance": "How strictly the model obeys the prompt (Flux's guidance value).",
    "sampler_name": (
        "How the result moves from noise toward the model's guess at each step; "
        "hover each choice for how it works and how long it takes."
    ),
    "scheduler": (
        "How the noise removed is spread across the steps: normal spreads it evenly, "
        "while karras and exponential take big steps first and small ones at the end, "
        "so more of the run goes to fine detail. It matters less than the Sampler and "
        "goes with it. To compare two, keep the seed and change only this, on two or "
        "three different prompts."
    ),
    "shift": _COMPOSITION_FOCUS,
    "shift_high": _COMPOSITION_FOCUS,

    "enhance_scale": (
        "How much bigger the enhanced version is than the render it came from. The "
        "bigger it gets, the more the pass has to invent."
    ),
    "enhance_steps": (
        "How many times the enhancement goes over the enlarged image. Around 20 is "
        "enough to build texture without redrawing anything."
    ),
    "enhance_denoise": (
        "How far the enhance may stray from the image it is refining (its denoise). "
        "0.15 adds skin and fabric texture; by 0.3 it starts re-imagining anatomy, "
        "which is where creases turn into wounds."
    ),
    "enhance_detail_fixes": (
        "Which parts the enhance goes back over and redraws on their own, and how "
        "hard it redraws each. This is what mends a mouth melted into its teeth or a "
        "finger too many, and it can afford to be bold where the whole-image pass "
        "cannot, since nothing outside the regions found is touched: around 0.45 "
        "actually re-forms a bad hand, while below 0.3 it only tidies the one it was "
        "given."
    ),
    "enhance_fix_prompts": (
        "The prompts a fix redraws its part toward and away from, put ahead of the "
        "image's own, and the LoRA it redraws through. A fix run with different "
        "ones makes a different version."
    ),

    "pose_transfer": (
        "On, the image takes its pose, or its whole layout, from the Structure image. "
        "Off, it is drawn from the prompts alone."
    ),
    "structure_image": (
        "The image whose pose, or whole layout, the new image copies. It keeps its own "
        "shape and is fitted inside Width and Height, with black around it."
    ),
    "control_mode": (
        "Which structure is lifted out of the structure image and held onto: its "
        "depth, or the skeleton of the people in it."
    ),
    "controlnet": "The model that holds the result to the structure image (a ControlNet).",
    "pose_unet_high": ("WAN's pose model for the first pass (high noise), which draws where "
                       "things are while following the structure image. It runs in place of "
                       "the usual model."),
    "pose_unet_low": ("WAN's pose model for the second pass (low noise), which finishes the "
                      "detail while following the structure image. It runs in place of the "
                      "usual model."),
    "controlnet_strength": (
        "How firmly the output is held to the structure image. Lower lets the prompt "
        "reshape things; higher traces the source closely."
    ),
    "controlnet_end": (
        "How far into the drawing the structure keeps being held. Letting go early "
        "lets the last steps add detail the structure has no opinion on."
    ),

    "width": (
        "The output width in pixels."
    ),
    "height": (
        "The output height in pixels."
    ),
    "frame_count": (
        "How long the video runs, in seconds — of real motion, at any frame rate. Pick "
        "a length or type one; it is rounded to the frames the model works in, and "
        "stops where the model stops."
    ),
    "frame_rate": (
        "How smooth the motion looks. The model always paces the action at 16 frames "
        "a second; a higher rate fills in the frames between those, so the video runs "
        "the same length at the same speed, just less steppy. Rates are multiples of "
        "16 because the frames are filled in a whole number at a time; anything else "
        "settles onto the nearest."
    ),

    "enable_audio": (
        "On, the video is saved with audio: what the prompts below describe, and "
        "her speaking on scenes with lines. Off, the video is saved with no audio."
    ),
    "audio_prompt": (
        "What the generated audio should be — what is heard, not what is seen in the "
        "video. It watches the finished motion while it scores."
    ),
    "audio_negative_prompt": "What to keep out of the generated audio.",
}


RECOMMENDED: dict[str, str] = {
    "video_start": (
        "Any second of the video; the run performs it from there for the Duration, "
        "and ends where the video does."
    ),
    "split_step": (
        "Leave it at 0, which hands over halfway through the steps and suits a "
        "Composition focus of 8; set by hand, between 40% and 60% of Steps is usual."
    ),
    "guidance": (
        "3.5 is the usual start."
    ),
    "sampler_name": (
        "Good choices: euler_ancestral (Euler a on model pages), dpmpp_2m with Step "
        "spacing karras (DPM++ 2M Karras) or dpmpp_sde with karras (DPM++ SDE "
        "Karras), the ones model pages recommend most."
    ),
    "scheduler": (
        "Good choices: normal or simple with euler and euler_ancestral, karras with "
        "the dpmpp ones (DPM++ 2M Karras on model pages)."
    ),
    "shift_high": (
        "8 is the usual start, 5 for a looping video."
    ),
    "enhance_detail_fixes": (
        "Good range: 0.3\u20130.5 for each part."
    ),
    "width": (
        "Good sizes: about one megapixel in all for SDXL, such as 832\u00d71216, 1024\u00d71024 "
        "or 1216\u00d7832; up to about two for Flux and T2I WAN 2.2."
    ),
    "height": (
        "Good sizes: about one megapixel in all for SDXL, such as 832\u00d71216, 1024\u00d71024 "
        "or 1216\u00d7832; up to about two for Flux and T2I WAN 2.2."
    ),
    "frame_count": (
        "A longer video is made in pieces, each starting on the last frame of the one "
        "before, and can drift."
    ),
    "frame_rate": (
        "Leave it at 16, as the model makes it, or use 32 for smoother motion."
    ),
}

OPTION_HELP: dict[str, dict[str, str]] = {
    "sampler_name": {
        "euler": (
            "Each step moves straight toward the model's guess of the finished result, "
            "so it settles smoothly and early. One model run per step, the quickest kind."
        ),
        "euler_ancestral": (
            "Euler a on model pages: euler plus a little fresh noise after every step, so "
            "small details keep being re-imagined, with livelier texture, and a change of "
            "Steps changes the small details. One model run per step, as fast as euler."
        ),
        "heun": (
            "Takes each step, checks it with a second guess and averages the two, so each "
            "step is more accurate. Two model runs per step, about twice as slow as "
            "euler."
        ),
        "heunpp2": (
            "heun with up to a third guess per step. Up to three model runs per step, the "
            "slowest of the ones that keep to Steps."
        ),
        "dpm_2": (
            "Checks each step with a second guess from halfway along it. Two model runs "
            "per step, about twice as slow as euler."
        ),
        "dpm_2_ancestral": (
            "dpm_2 plus a little fresh noise after every step, like euler_ancestral. Two "
            "model runs per step, about twice as slow as euler."
        ),
        "lms": (
            "Aims each step with the guesses from the last few steps. One model run per "
            "step, as fast as euler; it can wobble at low Steps."
        ),
        "dpm_fast": (
            "A quick solver that spends exactly Steps model runs and ignores Step "
            "spacing. About one model run per step, as fast as euler."
        ),
        "dpm_adaptive": (
            "Keeps going until the result stops changing, choosing its own number of "
            "steps and ignoring Steps and Step spacing. One model run per step or more, "
            "and the whole run often takes several times as long as euler's."
        ),
        "dpmpp_2s_ancestral": (
            "A DPM++ solver that takes a second guess at each step, plus a little fresh "
            "noise after it. Two model runs per step, about twice as slow as euler."
        ),
        "dpmpp_sde": (
            "A DPM++ solver with a second guess at each step and a measured amount of "
            "fresh noise, for detailed, lively results; with karras it is the DPM++ SDE "
            "Karras of model pages. Two model runs per step, about twice as slow as "
            "euler."
        ),
        "dpmpp_sde_gpu": (
            "dpmpp_sde with its fresh noise made on the graphics card, with similar "
            "results. Two model runs per step, about twice as slow as euler."
        ),
        "dpmpp_2m": (
            "Aims each step with the previous step's guess, so it is sharp and accurate "
            "at modest Steps; with karras it is the DPM++ 2M Karras many model pages "
            "recommend. One model run per step, as fast as euler."
        ),
        "dpmpp_2m_sde": (
            "dpmpp_2m plus a measured amount of fresh noise at each step, for more "
            "texture. One model run per step, as fast as euler."
        ),
        "dpmpp_2m_sde_gpu": (
            "dpmpp_2m_sde with its fresh noise made on the graphics card, with similar "
            "results. One model run per step, as fast as euler."
        ),
        "dpmpp_3m_sde": (
            "Aims each step with the last two steps' guesses, plus fresh noise; it wants "
            "a few more Steps than dpmpp_2m. One model run per step, as fast as euler."
        ),
        "dpmpp_3m_sde_gpu": (
            "dpmpp_3m_sde with its fresh noise made on the graphics card, with similar "
            "results. One model run per step, as fast as euler."
        ),
        "ddpm": (
            "The original diffusion sampler, adding fresh noise at every step; it needs "
            "many Steps to come out clean. One model run per step, as fast as euler."
        ),
        "lcm": (
            "Only for LCM models, which finish in 4 to 8 steps; on any other model it "
            "ruins the result. One model run per step, as fast as euler."
        ),
        "ddim": (
            "An early sampler that moves straight toward the guess, much like euler. One "
            "model run per step, as fast as euler."
        ),
        "uni_pc": (
            "Aims each step from earlier guesses and corrects it afterwards, which does "
            "well at low Steps. One model run per step, as fast as euler."
        ),
        "uni_pc_bh2": (
            "uni_pc with a different correction, often a little better at very low Steps. "
            "One model run per step, as fast as euler."
        ),
    },
}

def param_help(key: str) -> str:
    # Qt shows no tooltip at all for an empty string.
    return " ".join(filter(None, (PARAM_HELP.get(key, ""), RECOMMENDED.get(key, ""))))


def definition_help(pd: ParamDef, recommendation: str = "") -> str:
    return " ".join(filter(None, (PARAM_HELP.get(pd.key, ""), advice_help(pd, recommendation))))


def advice_help(pd: ParamDef, recommendation: str = "") -> str:
    return recommendation or " ".join(filter(None, (good_range_text(pd),
                                                    RECOMMENDED.get(pd.key, ""))))


def option_help(key: str, option: str) -> str:
    return OPTION_HELP.get(key, {}).get(option, "")


@looking_once
def with_the_picked_lora(tip: str, lora) -> str:
    about = " ".join(filter(None, (model_help(lora), trained_sentence(lora))))
    if not tip or not about:
        return tip or about
    return f"{tip}\n\n{model_title(lora)}: {about}"
