
## Test fixtures must be fabricated, never copied from the real library

Every fixture value that stands in for library data — a video title, a filename,
a performer or studio name, prompt text — must be **invented**. Never paste a
real one out of the media library to make a test feel realistic.

This is not a style note. It is the single thing that has actually leaked private
data into these repos: an agent writing a test reached for a real filename or
performer name because it was handy, and it rode into a public commit. Nothing in
the app's *design* pulls library text into source — the library lives outside
every repo, read at runtime through the git-ignored overlays — so this habit is
the only remaining path for a real name to get committed, and the only thing
stopping it is you following this rule.

Do not lean on the sanitize guard to catch it. `app_support.sanitize` fails
the suite when a **known** blocked term appears in the tracked tree, but a brand-
new performer name it has never seen passes every check and lands. The guard is a
backstop for names already known; it cannot see the next one.

So fabricate fully. Use `Jane Doe`, `Sample Studio`, `video one`, the
`alpha`/`beta`/`gamma` action placeholders the committed `content.example.json`
already uses. The near miss that still counts: taking a real filename and
changing a character or two — it is still that video, still that performer. Make
it up from scratch, don't lightly edit a real one.

## One word per thing, and the two that keep their second

A word the code invents costs every later reader a translation, and four words
for one thing cost four. So:

- A submitted piece of work is a **job** (`JobQueue`, `GenerationJob`,
  `job_for`, `held_jobs`), from the press to the saved row. **Re-roll** is kept
  for the action it names -- a fresh variation of a settings folder, or a fresh
  seed on one row (`start_reroll`, `reroll_image_seed`, `reroll_video_seed`)
  -- and for nothing else, the "+" that asks for one being the New tile
  (`NewTile`); the class that owns every generation
  the app makes was called `RerollController` for years, and its own docstring
  had to say "it also *is* the queue" to undo the name. **Run** is only a
  chained job pair taken as a whole, which is what `origin` stamps. A
  **generation** is the saved row.
- Work started and not finished is **in flight** (`InFlightItem`,
  `InFlightTile`, `inflight_items`). "Cooking" said the same thing in fifty
  comments and is gone.
- On disk a waiting row's status is **pending**; on screen the line calls it
  **queued**. Both are right and `display_status()` is the one place that says
  so -- do not restate it in prose, and never change the string on disk.
- The **folder key** is the value; `gallery.keys.settings_key` builds one from
  its three parts and `gallery.tree.settings_folder_key` derives one from a
  row. Those are two questions with one answer, not two names for it. What was
  a real collision -- `GenerateTab.settings_key()` returning the *pair*
  a folder key is built from, one word from its own `settings_folder_key()`
  returning the key -- is `workflow_and_signature()`.
- **Settings** and **config** are two things and keep two words: the
  settings are what the form holds, and a `ConfigSnapshot` is one reading of
  them. **Recipe** is no word of the user's, and nothing here says it: a
  video's settings are its settings, the video a combine takes them from is
  its source video (`source_video`, as "From source video" under the form
  says), and the action a video was launched as is its `action`. Only names already
  stored keep the old word, each read under it in one place: the two
  `generations` columns, which only the database code names
  (`db_schema.STORED_NAMES`), the overlay's old keys
  (`content._RENAMED_KEYS`), the saved Model / LoRA sort (`search.saved_sort`),
  the accepted animation settings' file (`animation_settings.SETTINGS_PATH`)
  and the family stamp's keys (`provenance.WORKFLOW`, `WORKFLOW_VERSION`,
  `BASIS`). Never say it to him or put it in anything new.
- **The code's word is the one the app shows.** What the gallery shows as a
  video is a video in the code, an image is an image, and either one is an
  item. "Clip", said consistently all through the source, is a word the
  screen never shows: an agent who learned it here asked him about "a clip
  opened in a tab", and he had to ask what a clip was (2026-09-26). The
  audit's vocabulary pass above made each thing one word and never held the
  words against the screen, which is how "clip" passed it. Names that belong
  to something else keep theirs: CLIP the text model and its ComfyUI nodes,
  the clipboard, and Fun Time's Clip seconds. Genau's own videos are flicks
  in the code, and on screen they take the word the settings all of Haglio
  share give them, genau_flick_words.
- **A source image and a starting frame are two things.** A video's starting
  frame is the frame it starts on; its source image is an image that was
  animated into it, so that image is the video's starting frame, while a T2V
  video has a starting frame and no source image. So a video animated from a
  T2V video's frame reads "From starting frame of" and that T2V video reads
  "Starting frame animated in", where one animated from an image reads "From
  source image" (his ruling, 2026-11-05, after both headings were changed to
  say source image and read as false). A video this app makes from words
  alone keeps its starting frame as an image of its own, out of sight, as a
  site's video does (`starting_frames`, given as the video lands and by the
  library's upkeep), so Combine and every image box take the video (his ask,
  2026-12-09).
- **An item is an image, a video or a flick, and one place says which.**
  `media.ItemType` names the three, and `gallery.item_type_of(row)` is the
  only code that answers for a row: what a looping workflow made is a flick,
  and so is a video no model made that sits in a folder Genau keeps. A flick
  has a folder of its own in the TOC, after Images and Videos, and an icon of
  its own, and every text that names an item's type says the word the shared
  settings give a flick (`content.item_words`). Combine makes one type at a
  time, a video or a flick, and offers only items of that type as its source.
  `MediaType` says only how a file is kept and played, as an image file or a
  video file (`ItemType.filed_as`). A flick's folders keep the keys they had
  when a flick was filed under Videos, so no item was renamed; only the top
  folder's key says flick (`gallery.media_folder_holding`).
- **An item is an image or a video, never anything else.**
  The code once called an image by another word, and still says "record" where
  it means an item or the row behind one. Neither was the user's word, and an
  agent who read them here said them to him: a loading-screen line spoke of
  one record per image under the old word, and he could not tell what it
  meant. So an agent says image, video and item, to him and on the screen.
  What was no image took a name of its own: the small one on a tile, a row or
  a tile is a **thumbnail**, one frame of a video or of this window sent to
  the headset is a **frame**, his drawings on the action setter tool's buttons
  and the OSR2 controls' drawing are **drawings**, and what a run is making,
  in the help for its settings, is the **result**. A saved name moves with
  the word (2026-12-06): the image-state column, the folders of his drawings
  (`action_drawings`), `images_being_looked_over.json` and the `outside image:`
  workflow names were each moved by a step that ran once production had
  opened under it and then went, and a trainable look's folder is the
  overlay's `images` key.
- **An item made better is enhanced on the screen, whoever did it.** An image
  this app re-samples and a video run through Topaz are both enhanced
  items to the user: the Enhanced folder, the slideshow's Enhanced filter, a
  tooltip, an empty folder's line and a phrase he says to the app say enhance,
  enhanced or enhancement, and none says upscale. That is the word this code and Evolver's use for Topaz's
  work (`UPSCALE_SUFFIX`, the `evolver_upscale` column), and an
  agent who read it here put "upscaled videos" in the Enhanced folder's
  tooltip. The code keeps upscale for Topaz's step and for ComfyUI's (the
  `upscale_model` an enhancement runs first), and the screen keeps it only
  where it names that first step of an enhancement: the Upscaler, the Upscale
  Factor, and the help that says an enhancement is an upscale and a re-sample.
- **An item's actions are actions, and a site's word is its site action.**
  What an item's image actions, video actions and checkboxes say is its
  actions (`item_actions`, `ItemActions`, `actions_of`), never its labels:
  the code said labels until 2026-11-07, and he did not know the word. The
  word another site gives a video it made is its site action, one of the
  settings that made it, kept in its record's `action` and never one of its
  actions. Saved names keep the old word, read under the new one: a
  record's actions are stored under `labels` (`STORED_ACTIONS_KEY`), and the
  gallery's published list is the `combined_labels` column.
- **Where the screen names nothing, the code takes the user's word.** The
  list of folders down the left of the gallery is the **TOC** (tree of
  contents, his word since 2026-10-30; table of contents before that), and
  the marks that open and shut its folders are its **carets**: no label
  names either, and those are the words the user and the app's designers use. So the code says `toc` and `caret`, an agent
  writing to the user says TOC and caret, and other names for the same two
  things -- tree, folder list, folder tree, arrow, chevron -- take nothing
  new. The back and forward buttons' chevrons and the text cursor's caret
  are other things, and keep their words. A folder with no folders inside
  it, and so no caret, is a **leaf folder**: the settings folders at the
  end of each path, which hold the items themselves.
- **A running Populate is Populate, never a loop, and Auto-generate is the
  Request's.** Loop is the slideshow's word, for playing one row of its nav
  map over and over ("Loop off" says it stopped). The code called a running
  Populate "the loop", an agent repeated the word to the user, and he had to
  ask what it meant. So the code names it after the button, and so does
  every message to him. The button was Auto-Generate until 2026-11-07, when
  he gave that word to the switch beside a Generate tab's Request, which
  generates each time the model comes back with its changes, and renamed the
  button Populate.
- **The parts no label names have the user's names too, and an agent says
  them: HUD, Job Queue, Core and Standalone.** The **HUD** is the controls a
  Funestra draws over what it plays, a slideshow's included; the **Job
  Queue** is the list of jobs in flight or waiting, in Core and at the foot
  of a slideshow's HUD; **Core** is this app's main window, which a Fun Time
  session shows in the place of its Random Faves Browser (the **RFB**), one
  of the two hidden while the other shows; and
  **Standalone** is this app run on its own, outside a Fun Time session.
  The code says the same four: `hud` (`gui/slideshow_hud.py`, `Hud`), the
  Job Queue (`JobQueueView` in Core and `gui/hud_queue.py` on a HUD, with
  `JobQueue` the controller behind both), `core` (`gui/core.py`, `Core`) and
  `standalone`, and no part of this app is a panel: a Generate tab, the Enhance
  pane, the Combine and the OSR2 controls each have their own word. So no agent reaches for
  another word: an audit that called the HUD a "panel" and Standalone
  "on its own" left him asking whether each meant his word.
- **`glossary.json` lists the things on this app's screen and their words, and
  `tests/test_glossary.py` holds the code to it.** One row per thing: the word
  on the screen, the word the user says, the words the code says today, the one
  word the code is to say, and whether he has ruled. A noun the code reaches
  for to name a drawn thing (tile, card, badge, chip, scrim, plate, strip, cell,
  slot, pane, panel, console, band, toast, and the rest `app_support.glossary`
  names) is a
  row there before it is a word in the code, so a new name is a row he rules
  on rather than a word an agent invents. A rename moves the old word from the
  row's `code_today` to its `retired`, which the test then holds at zero, and a
  row naming a code word the code no longer says is stale, which the test says
  too. A thing with no word of his yet has a row that says so, and the next
  piece of work on that thing asks him for one.

## The shared packages come from the install, at the versions `pyproject.toml` names

`app_support`, `funestra`, `shared_ui` and `voice_core` are pinned
dependencies installed into `.venv` — never the checkouts beside this one.
Both launchers run that venv and nothing else, and a Fun Time session starts
this app through it too. That venv is also every other agent's test runner,
so a branch never installs into it: to run a sibling version the venv does not
hold — an unlanded change, or a pin the branch moves — put a checkout of it
first on `PYTHONPATH` for the suite, and give the preview a launcher of its own
in the worktree's git-ignored `state/` that sets the same `PYTHONPATH`. A
funestra checkout used that way needs nothing copied in, since funestra finds
`libmpv-2.dll` in `%USERPROFILE%\.haglio\libmpv\` from any checkout, and is one
you made: another session's
goes when that session is done with it, and a suite that lost one partway on
2026-09-27 failed on `No module named 'player_core.mpv_player'`. Moving a pin is this repo's own commit,
with its own suite to answer for it, and a new shared_ui release reaches this
app only beside a funestra release that names the same one: pip refuses an
install that asks for two tags of one sibling. Never reinstall `.venv` while
Origenerator or a Fun Time session may be running.

## The whole test run goes side by side, in about three minutes

```bash
"<primary checkout>/.venv/Scripts/python.exe" -m pytest -x -q -n 8
```

from the worktree. That is every test and every check, each once, dealt among
eight worker processes by pytest-xdist: about two and a half minutes on this
computer, against eighteen in one process, so it is the run to make before
every commit, never a few nearby files in its place.

- The coverage floor is held over all eight workers' measurements together;
  the family's checks and the blocked-word check run in whichever worker each
  is dealt to.
- Each worker keeps a state folder of its own (`tests/scratch.py`). A test
  that writes where two workers meet (a fixed name in the temp folder, a fixed
  port, a named Windows object) fails only in this run, so give it `tmp_path`
  or a free port.
- The workers run below normal priority (app_support sets it), so what he
  is using on the computer comes first, and the run takes longer while the
  computer is busy: 5:32 beside his Origenerator and three other suites.
- A run that names test files or narrows with `-k` goes in one process, as
  before, since dealing it out takes longer than it saves.
- A worker that dies natively is named with the test it was running. Three
  `Windows fatal exception: code 0xe0000001` dumps in a green run's output are
  `tests/test_windows_toast.py` having Windows refuse a toast on
  purpose, never a crash.
- `-n` is pytest-xdist's, which the `dev` extra names and the production updater
  installs. A venv without it answers `unrecognized arguments: -n`.
- GitHub still runs the suite shuffled, in four parts on four machines.

## A model dropdown offers only what its graph can run

`ComfyUI/models/<category>` is a folder, not a catalogue. `checkpoints` holds WAN
and LTX video models beside the SDXL ones; `diffusion_models` holds WAN, Flux,
Qwen and bare SDXL UNets together; `loras` holds a LoRA for every one of those,
plus the occasional full checkpoint filed there by mistake. So a dropdown built
from a plain folder listing offers runs that can only error — and worse, presents
them as choices the user is being asked to make. That is exactly how the SDXL
T2I form came to show WAN 2.2's high/low expert pairs, with nothing to
say which one to pick or that neither belonged.

So every dropdown states what its graph runs: `model_dropdown(key, label, default,
folder, accepts=…)`, which lists that folder with `list_model_files(category,
fallback, accepts=…)` and keeps it on the dropdown, and `list_lora_files(fallback,
accepts=…)`, with `accepts` a family
from `workflows/model_arch.py`, a tuple of them, or `ANY` for a category that
genuinely takes anything (the ESRGAN upscalers). Add `expert="high"` / `"low"` on
a slot that fills one half of WAN 2.2's expert pair. `accepts` is keyword-only
with no default, so a new workflow cannot list a folder without answering the
question — forgetting is a `TypeError`, not a dropdown that quietly went back to
offering everything. Two registry-wide tests in `tests/test_workflows.py` cover
every workflow, present and future, so nothing here needs a name added to a list.

The families are read from each file's own header, never its name — installed
here is a checkpoint whose name says Flux and whose tensors say SDXL, and the
tensors are right. A WAN model's patch embedding says its kind too (16 channels
text-to-video, `ref_conv` Fun Control), so the image-to-video forms take neither,
and the SDXL graphs, which decode with the SDXL VAE, take no SD 1.5 checkpoint.
A WAN LoRA's header cannot say which of the two it was trained for, so there
the base model Civitai files it under decides (`base_models.json`, written by
`tools/record_from_civitai.py`), and one filed under text-to-video is left out
of the image-to-video forms too. A fix's own LoRA, in `loras\fixes`, is offered
in no LoRA dropdown but its own fix's prompts window, his decision (2026-10-29):
each fix's LoRA is trained for that fix alone. Krea 2 T2I's LoRA rows follow
the Model picked beside them (`ParamDef.beside_model`): a LoRA leaves them while
its base model and the Model's are both written down and neither is the other
or a kind of it (`base_models._KIND_OF`: Raw and Turbo are kinds of Krea 2, and
two kinds of it are apart). So the LoRA that turns Raw into Turbo, written down
by hand as made for Krea 2 Raw, is offered beside Raw alone (his decision,
2026-10-29).
**Unrecognized is not unwanted:**
`describe()` returns `arch=None` for a file it cannot read or match, and every
filter keeps those. Be wrong in that direction. A listed option that errors on
submit costs one run and says why; a working model missing from the dropdown has
no symptom at all, and the user cannot even tell there is something to look for.
The near miss that still counts: tightening a signature so an unfamiliar file
lands in a family rather than in `None` — a confident wrong answer hides the
model, where the honest shrug only leaves it listed.

## Adding a person to an image is a Krea 2 edit, and takes AI images alone

"I2I Krea 2 (Add a Person)" (`workflows/krea2_add_person.py`) adds the person
its Positive prompt describes to the image in its Image box (his choice,
2026-12-25, over taking the person from a second image). It takes only an AI
image: Generate stays gray for a file that is no item, an item no model made
and a frame of a video no model made (`frames_taken.is_ai`), because nothing
here puts real people into scenes they were not in. It runs on the
`comfyui-krea2edit` nodes in ComfyUI's `custom_nodes` and on a LoRA in
`loras\image_edit`, a folder no LoRA dropdown lists
(`model_files.EDIT_LORA_FOLDER`), and ComfyUI loads nodes only as it starts.
What it shares with T2I Krea 2 is `workflows/krea2_model.py`.

## A model is shown by its title, and installing one gives it its title

The dropdowns, the TOC and the Enhancements name a model or LoRA file by
its title (`model_titles.model_title`): the name its page on Civitai or Hugging
Face gives it, tidied, with the version where two files would otherwise read
alike. A model's title then shows its size, full or half, read from inside the
file, and never which pass of WAN's pair it is for, since the dropdown's label
says so (his decision, 2026-11-10). A LoRA's title is the other way round:
its parentheses say only which pass it is for, High or Low, and any other
note a title writes there shows outside them (his rule, 2026-11-14). A title that says what its model makes from what --
T2I, I2V, T2V and the like -- shows that first (`what_from_what.kind_first`),
as every workflow's name does, so the TOC's alphabetical order groups them (his
rule, 2026-11-12); a title is still written down as its page gives it. Its tooltip says what the model is, from
`model_descriptions.json` beside the titles, then explains each word of its
title a person would wonder about (`title_words`), then its size
(`precision`). Titles live in `model_titles.json` beside
the library's records (`config.MODEL_TITLES_PATH`), keyed by the file's name
without its extension, and outside the repo, since many of them name what the
library holds. A file with no title is shown by its name, and a fix's LoRA by
its fix and its version. So an agent installing a model writes its title
there in the same piece of work, and a sentence saying what the model is in
`model_descriptions.json`, read off its page: the user asked for titles in place of
filenames (2026-10-24), and a model added without one is the filename again.

A title that ends in a number pair, "Example Look 1.0", is a base and a
version (`model_titles.versioned`), and every LoRA trained here is named
after the version that follows the highest its base already has
(`lora_versions.next_version`: 1.0, then 1.1, and so on), in the folder of
the version it follows, so no file is ever written over (his rule, 2026-10-25:
gallery records name the file). A version older than the newest shows the trash
in place of Retrain, which sends its file to the Recycle Bin (his decision,
2026-11-04); its title and trigger words stay written down, so an item naming it
still reads as that version and its warning's click moves to the newest, trigger
word included. The fix LoRAs from before versions, named by
the minute they finished, keep their names and read as 1.0, 1.1 and so on in
the order they were trained. When a picked LoRA's title carries a version, its
dropdown's tooltip ends with the date its own header says it finished
training (`model_titles.trained_sentence`; kohya and musubi-tuner both write
it), on the settings form's LoRA rows and in a fix's prompts window alike,
which is where he chose to see it (2026-10-29). A trained look LoRA's title
and trigger words are written when the app takes the finished version
(`look_training.take`).
Installing a LoRA also writes down the trigger words it answers to and the base
model Civitai files it under, beside the titles in `trigger_words.json` and
`base_models.json`, by running `tools/record_from_civitai.py`; a LoRA trained
here gets its word written there by hand, from its training, and a base model
Civitai lacks or files too broadly is written there by hand too, which the tool
then leaves as it is. What a LoRA's page recommends -- its strength, steps,
guidance and shift, each as [lowest, highest] -- is read off that page by hand
and written in `lora_recommendations.json` beside them
(`config.LORA_RECOMMENDATIONS_PATH`), `{}` where the page recommends nothing:
that record is all the form's "page recommends" warnings know, and LoRAs
installed without one went unwarned until he asked why (2026-11-13). The
recorder ends by counting the installed LoRAs still missing a title, a
description or page advice, so a count above zero is installing left
unfinished.

## What a generation shows is said by hand, never read off its prompt

Each item's actions answer it and nothing else does (`item_actions`): its image
actions and image checkboxes, and a video's video actions and video checkbox, set
with the action setter tool or the checkboxes on a Generate tab's Action row. A
video's image actions are its start image's, or its own when it has none
(`gallery.source_image.image_actions_row`), and a slideshow's nav map names a row
for the image's actions and then the video's, each once (`nav_map`). The setter
tool's buttons stand for those actions, and a press saves the actions, never the
button (his decision, 2026-11-06); the overlay's `image_actions` and
`video_actions` say which actions each button stands for. The old `image_state`
and `action` columns are read only to carry the answers given before that over
(`former_actions`), and by Combine until it reads the actions too.

It used to be worked out from the prompt, by matching each action's keywords in
`actions` against the stored text. That answer named every nav map row and
narrowed the show's action filter, and it was wrong often enough to be worse than
nothing: it named rows for an action none of them shows, which the user found off the nav map
(2026-09-21). He called the mechanism garbage and had it removed, with the spoken
"genau it" that animated an image as whatever its prompt read as (2026-09-22).
`actions` is now a plain list of the action names.

So nothing in this repo may go back to guessing from a prompt, however tempting a
blank row looks: a blank says the image has not been sorted, which is a thing to
fix in the action setter tool, not in code. The near miss that still counts: a
"fallback" that reads the prompt only when the hand-set answer is missing — that
is exactly the shape that was removed, and it leaves one question with two
answers again.

## A Request is the one path to the local model, and the model's notes are his

The local models (served by Ollama on this machine at `config.LOCAL_LLM_BASE_URL`)
are asked through `local_llm.ask`, Ollama's own chat door, and nothing else. A
Request is answered by `config.REQUEST_LLM_MODEL`, the larger of the two, which
takes ten seconds to a minute and a half to load and so is asked only where he
waits on purpose; the notes on the collection and a search's widening, which
waits fifteen seconds at most, are `config.LOCAL_LLM_MODEL`'s. A machine that
runs this app has both pulled (`ollama pull`). A Request, spoken or typed, is worked out by
`prompt_edit.work_out` through `gui/request_answering.RequestAnswerer`, which
is the one place a Request is asked. Never a second path beside Request: two
paths to the model would answer the same words two ways, and one of them would
be the path nobody checked keeps the model sandboxed. The model reads his
prompts only there, speaks only to him, and reaches neither an agent nor the
internet; its cloud models and web search are off by his environment, not by
this code, so no test and no agent turns them on.

A Request to add a thing his prompts already have never reaches the model.
`his_edits.the_way_he_adds` reads his latest prompts that have the thing,
takes the one most like the prompt in hand whose wording of the thing is
most like the others', and adds every part of it that names the thing, to
the Positive prompt and to the Negative prompt alike (his expectation,
2026-11-24: the thing as he usually writes it, with what he usually keeps
out about it). A thing many of his prompts have also brings the part holding a word
those prompts usually have and his other prompts seldom do, when the prompt
lacks that word (asked to add a part of a man, a prompt with no man gains the
man, his rule). A Request for none of a thing (no, without, remove) never
reaches the model either: the parts naming it leave the Positive prompt, the
thing goes in the Negative prompt, and nothing else changes, since the model
answered one by rewriting a part he had not named. All of it replaced
statistics on what his prompts "usually" hold with a thing, model questions
asked after them, and a copy of only what his hand edits had added, which
between them added unrelated parts or too little through five days of review
(2026-11-24); nothing goes back to those. `python -m origenerator.request_measure [how many]` scores the answering
against his own edits, each asked for as a Request with only his earlier
prompts known, and writes scores alone to `state/request_measure.txt`. A
change to how a Request is answered is measured there before it goes to him:
by an agent where the model is not asked, and by him from a launcher where it
is, since the run then takes the graphics card's claim.

The model and ComfyUI do not fit on the graphics card together.
`graphics_card.wait_for_the_graphics_card` waits for ComfyUI's queue to drain, takes the
card's one claim (`origenerator/card_claim.py`, which the LoRA trainers take too), asks
ComfyUI to let go of its models, and `let_go_of_the_graphics_card` gives the claim back;
a Request that waits past `RequestAnswerer`'s deadline, or that the model cannot
answer, changes nothing and says so (`prompt_edit.unanswered`); the word rules that
once answered in the model's place appended his words to the prompt without a
word, which he called nonsense (2026-11-06). The Job Queue holds its line while the
model is answering (`JobQueue.model_hold`), so a job
submitted meanwhile waits rather than meeting a card the model is on.

A Request's model stays loaded after it answers, the claim still this app's, so
the next Request is answered without loading it again or asking ComfyUI to let go
of its models a second time. `ModelHold` is the one place that knows it stayed:
the Job Queue sends it away (`ModelHold.send_away`, then
`request_answering.leave_the_graphics_card` off the UI thread) before it hands ComfyUI a
job, after `config.REQUEST_MODEL_STAYS_LOADED_S` with no Request, and as the app
closes. Ollama is asked to keep the model a minute longer than that, so a copy of
the app that died takes its model with it. Nothing else may hand ComfyUI a job
while the app is open without sending the model away the same way.

The notes on the collection (`collection_notes.json` beside the library's
records, `config.COLLECTION_NOTES_PATH`) are the model's reading of his
prompts, batch by batch and then as patterns. They are his the way the prompts
are: no agent reads them, prints them, or says what they contain, and every
test's notes are invented. `origenerator.downtime` writes them while
Origenerator is closed, in sittings that pick up where the last stopped, and
takes them again once the collection has grown a tenth; a preview leaves them
to production, so a preview answers Requests with the notes production wrote,
or with none. Any trial of the model on his real prompts is one he runs
himself from a launcher and judges; an agent's trials use invented prompts.

Each turn of the exchange that led to an item is kept in `request_turns` (what
he said, what the model answered, the prompt pair before and after), and
`db.requests.exchange_of` walks the Requested-from links so the model remembers
the whole chain when he asks again on the item it made. The pairs are prompts,
so the table is read the way the rest of the gallery database is: its schema,
never its rows.

## Where ComfyUI saves, and how an output reaches the library

ComfyUI saves into a folder of its own (`comfyui_output_dir` in the settings
all of Haglio shares), outside the library, and refuses to save into or read
from anything a link inside that folder points at (its realpath check, since
2026-07-02). So each run saves into `origenerator/<prompt id>/` there
(`library_filing.saving_into_its_run_folder`; a past output or picked image
the run reads reaches ComfyUI the way every file kept outside its folders
does, as a copy in its temp folder, `comfyui_inputs`), and completion files
each finished file into its home among the library's items
(`file_into_library`; `library_homes` says which folder that is, in
app_support's `library_layout`), numbered after the highest number any file
among the items wears, those in Trash included, or any held in this app's own
Trash. That last part is his rule (2026-10-24): a name another item had is
never given out while that item can come back, and a skipped number is
fine. A file put back from Trash whose name a newer file has anyway comes back
under the next free number, and its item lists that name, so no two items ever
list one file. A record names its file's folder from the library's root
(`items/...`), and any other folder it names is one of ComfyUI's.

A run's folder names its run, so what is saved there reaches the library only
on that run's own row: a run ComfyUI finished and then forgot (it forgets every
run when it restarts) is written down at launch from what its folder holds
(`inflight.reconcile_in_flight`), and nothing else ever moves a run's files.
What a run left with no row to take it -- one canceled that ComfyUI finished
anyway -- stays where ComfyUI saved it, and a file already in the library whose
graph names a run this app has a record of, deleted items' runs included, is
passed over by the import (`library_filing.run_that_saved`). Importing such a
file as an item of its own is how items came to name ComfyUI's temporary copy
of their start image, October to December 2026: the graph in the file names
the copy ComfyUI was handed, and only the run's own row names the image. So
nothing read from a graph is ever a `[temp]` name either. What
another program saves in ComfyUI's folder stays there too, and the gallery
reads it in place (`OutputPlaces.files`).

The library's `items` folder is the only place this app looks for an item.
The folders it kept items in before December 2026 are gone from the disk, and
so is everything here that looked in them (his ruling, 2026-12-13: "why not
_only_ look in the new folders?"). So no setting of this app's says where its
images or videos are, and none is to be added.

## The library is put right by the command Evolver runs, never as the app opens

Opening Origenerator asks the library for two things: the commit this copy
runs, and the runs that were in flight. Everything that puts the library right
-- following moved files, importing what other programs saved, filling in what
a record lacks, folding and repairing, the copy of the records for backup --
is `library_upkeep.UPKEEP`, and `origenerator.downtime` runs it whenever
Origenerator is closed, which Evolver asks for on every run (his ruling,
2026-12-12: "It should not have any of these sorts of 'fix the library' steps.
Anything like that is the domain of Evolver"). So a new repair, a backfill
included, is a pass there, and never a step of the launch, a line on the
loading screen or work behind the window in Fun Time. What a new item needs is
given as it lands instead (`inflight.finish_what_landed` for a run that lands
while the app is closed). The upkeep leaves a file saved in the last five
minutes to the run still landing it, and stops at the pass in hand when the
app opens. A preview never runs it.

## Every job queued on ComfyUI says what it is

Every job this repo's code hands ComfyUI carries a short name saying what the
work is and who asked for it (`ComfyUIApi(job_name=...)`), and a connection
with no name refuses to submit (`Unnamed`): the Job Queue lists the jobs of
other programs by those names when he hovers over its line about them (his
request, 2026-12-11). So a script an agent writes to make demo jobs for a new
workflow names them `Demo for "<the session's title>"`, and a new program
that queues work gives itself a name the same way; a job with none shows as
"(no name)".

## Generate on a site's image asks the site, in a Chrome nobody sees

A site's image whose site has an image page named in the settings all of
Haglio shares (`site_pages`, `{site: {"image": address, "video": address}}`,
read by `sites`) has a live Generate (`OutsideWorkflow.makes_on_its_site`).
A press never goes to ComfyUI or the Job Queue (his ruling, 2026-11-23: the
site runs beside anything ComfyUI is doing): `gui/site_generations` writes a
running row at once, so the image shows as a tile among the items, and makes
the images one after another off the window's thread.

- The site's page is opened in Chrome on a desktop of its own
  (`unseen_desktop`), so no window, taskbar button or change of focus reaches
  his screen, on the profile all of Haglio keeps for the sites,
  `~/.haglio/site_chrome` (`app_support.site_chrome`), which is where the
  site's sign-in is kept and where Evolver reads, signed in, a page the site
  shows no one else. One profile runs one Chrome, so a Chrome is started on
  it only under its claim, which `SiteChrome` waits for and holds until it
  closes. His own Chrome profile cannot be used: a window opened in a Chrome
  that is already running lands on his desktop and takes the focus.
- `site_chrome` drives that Chrome over its DevTools port. `site_generation`
  goes to the address app_support's `site_pages.page_address` packs the form's
  settings into, runs Fun Time's fill script on the page (the private
  `regen_autofill.user.js` in Fun Time's production checkout, found with
  `site_pages.fill_script`, the one piece of code that knows the site's form
  for both apps), and reads `window.funTimeMade`, which the script sets once
  the site has answered its GENERATE: the image's address and the seed.
- When the script says the site is signed out, the page is shown in a Chrome
  he can see until he has signed in, then closed, and the image is made
  unseen. That window is the only one this feature ever shows.
- `site_items` files the downloaded image with the images this app makes,
  numbered like them, as that site's image, under the seed the site used. A
  seed left random on the form is left for the site to pick, since this app's
  random seeds are larger than a site takes.
- A row left running by a copy of the app that died is cleared at the next
  launch like any run ComfyUI no longer knows.
- When the site answers without an image, the script hands on the site's own
  message, and the Generation failed window shows it after "<site> said:".
  That message can quote his prompt (a moderation refusal names the phrase it
  objected to), so it is his the way a prompt is: it goes to the window and
  the gallery's record and is never logged, and an agent checking a refusal
  reads the answer's keys and its `status`, never its `message`. The site
  warns that repeated refusals can end the account, so nothing here ever
  asks again by itself.
- A site whose `site_pages` entry also holds `image_options` gets dropdowns
  on its image's tab (`sites.SiteOptions`, `gui/site_dropdowns.py`): Model,
  Style, Creativity, Quality and Geometry. The options say, per model,
  which sizes each Quality gives each geometry and which styles the model has,
  so Style follows the Model, and Style is left off under a model that has
  none (his decisions, 2026-11-24). Geometry offers Portrait, Square and
  Landscape, whichever of them the site's sizes come in, and each Quality
  item says its size in the Geometry picked, as "High (1120 × 1440)";
  every site form's Size section is made that one way (his ruling,
  2026-12-08). The Width and Height rows are built and hidden and keep their
  recorded keys, `resolution` under Width and `aspect_ratio` under Height,
  so no item changes its folder, and an older item keeps what its record
  says until something else is picked.
- A site renames its models, and can give an old name to a new model. A
  record says its model in the names of the day it was made unless it
  carries `sites.NAMED_AS_TODAY`, which the tab adds once a model is picked
  from the dropdown. So an older item's Model starts on the model that made
  it, under today's name (the options' `renamed_models`), and that is the
  model the site is asked for (his decision, 2026-11-24).
- The fill script submits nothing when the site's form did not take a
  setting it was given, or when the account holds fewer tokens than the
  press costs; the Generation failed window says which.
- Each Quality item ends with what it costs, and the Quality row ends with
  the tokens the account has left (his decisions, 2026-12-11). Nothing in
  the settings holds a price: each is read off the site's page in the
  unseen Chrome, the form filled as for a generation but never submitted,
  then its GENERATE and Tokens buttons read (`site_generation.priced_on`).
  `SiteGenerations` reads them in the queue that makes the site's items,
  since one profile runs one Chrome, once per model and duration while a
  site's form is in sight, and the tokens again after each item of that
  site. A video from an image has no prices, since its page opens only on
  an image the site made, and a price not read shows nothing. A Quality the
  site's page shows no price for ends with "free", and the Quality row's copy
  button copies the item with the tokens left after it (his decisions,
  2026-12-14).

- A site's video made from its prompt alone is made the same way, on the
  site's video page, once the site's entry holds `video_options`
  (`OutsideWorkflow.makes_on_its_site`). The site answers its Generate at
  once with the id the video will have, and the script reports the video's
  address when the page shows it, minutes later (`site_generation.
  ANSWERS_WITHIN_S`). Its tab has Model, Quality, Geometry and Duration:
  Quality and Duration follow the Model, and the video form has no Style,
  Creativity, seed or negative prompt; its Creativity row is built and
  hidden, since a video's folder key has always held that setting.
  Duration is kept only when it is not the site's shortest (`keyed_only_when_on`), so no older video changes its
  folder, and an older video's Duration is read from how long the video is
  (`OutsideWorkflow.what_only_its_file_says`).

- A site's video made from an image is made in two steps (his ruling,
  2026-12-06: make its starting image on the site again, then the video from
  it), since the site's video page starts only from an image already on the
  account and never from a file. `SiteGenerations` asks the image page for the
  video's source image again, from that image's own settings and seed, and
  then opens the address the site's entry names as `video_from_image` on the
  image the site just made (`sites.asking_for_a_video_from`). That page drops
  what its address asks, so what is asked is left on the page for the fill
  script (`site_generation.ASKED_OF_THE_SCRIPT`). The image made again is
  filed as an image of its own and the new video starts from it, also when
  the site then refuses the video. A video whose starting image no site made
  (a frame taken from the video) is not asked for. Such a video's tab takes
  its dropdowns from the entry's `video_from_image_options`: the form that
  starts from an image names its qualities differently under each model and
  sizes the video by the image, so the tab has no Geometry and its
  Quality items say no size. An older video's Quality starts on the name that form gives
  it today (the options' `renamed_qualities`, per model's sizes), kept in
  its record under its old name until another is picked.

- A site's video is filed by its site actions, and its tab picks them. The
  site's video page takes up to two actions, a list to each model, kept in
  the site's entry as `actions` beside `video_options` and
  `video_from_image_options` (read off the site's page) with
  `renamed_actions` for one the site has respelled, or for an id the site's
  page code gave an action (Evolver wrote those ids down as it read each
  video's page), named there as the action the site shows, "" for an id
  that was no action at all. A video's record keeps
  them in its `action`, joined by ", ", and nowhere else. Every place that
  files or names a site's item reads its record through
  `gallery.recorded_as_filed`: the model under the name the site gives it
  today, and the site actions in alphabetical order as `site_action_1` and
  `site_action_2` (`sites.SITE_ACTIONS`), which are a video's LoRA keys, so
  the folders under a model are the combinations of site actions, "(no site
  action)" for none (his ask, 2026-12-14). The tab's two rows, Site action 1
  and Site action 2, follow the Model, and an action the site no longer
  lists stays shown on an older video. Fun Time's fill script presses them
  in the page's Actions panel and lets go of any the panel was left on; it
  submits nothing when the panel has no action of that name.

## The gallery holds the videos no model made, where they are kept

Origenerator's gallery is to hold every Haglio video and image, the ones no
model made included (his decision, 2026-11-15, which replaced his July rule that
Origenerator never reaches into Evolver; "everything goes in there", 2026-11-17).
`non_ai_videos.scan` writes an item for each one the apps play
(`non_ai_videos.played_from`), and moves no file: the videos and Genau's
flicks among the library's items whose folders say no model made them, VR ones
included. The VR ones are on the pCloud drive alone, behind links in the
library, so a copy of the app without that drive brings none of them in. The
item's source is `non_ai`
(`GenerationSource.NON_AI`), which app_support's `made_here` answers no for, and
its workflow is `non-ai:` and the folder it is filed under
(`workflows.non_ai.folder_of_what_is_filed_at`), so the TOC shows one
folder per pair, marked N where a workflow's is marked W and a site's S, the N
folders first (`folder_kind`). The folder's name shows with its first letter
capitalized, a first folder called other shows as (other/unknown), and the
overlay's `display_names` can give any of them another name
(`workflows/non_ai.py`). A Non-AI folder holds its leaf folders directly, with
no Model or LoRA folder between, one leaf per folder on disk, labeled the same
way with that folder's path past the two parts that name the N folder. In a
reorganized library the folder is worked out from where the video is filed
(`folder_of_what_is_filed_at`), by his design: the subcategory then
the category ("sample full"), VR before both for a VR video, and one folder for
all of Genaumacher's, holding a leaf per subcategory and one for VR. A video
already somewhere inside the folder its place names stays in the leaf it is in,
since the leaves from before the reorganization are his. The command Evolver
runs for a Site's videos (`outside_video_entries`) brings these in too. A
video Evolver replaces with its enhanced copy keeps its item, which then
names that copy (`follow_enhanced_copies`, at every scan); an item an earlier
scan made for that copy alone is folded into it.

Whether such a video is a favorite is the gallery's own, as an AI video's
is, and Fun Time and Evolver read and set it here: a scan (`non_ai_videos.scan`,
in the command Evolver runs) takes a favorite its record under the library's
`metadata` folder still holds from before the gallery took over keeping it,
once for each video (`FAVORITE_TAKEN_UP_KEY`), and never takes one off because
of a record. The command that sets one (`ai_video_records favorite`) scans first
when the video is not in the gallery yet. Which full video a clip
was cut from, and how many seconds into it, is the gallery's own: the upkeep
finds it in the frames (`full_videos.find_full_videos`), decoding a few full
videos a pass and remembering which it has looked in (a video whose file could
be read only partway, as while pCloud is still filling it, counts as not looked
in), and a scan takes the
link Evolver once found from the record only for a clip the gallery has no
link for. What it is called
is the gallery's own (`name_the_videos`): a clip is named for who is in it and
what it was cut from, as its record says, every version of a full video takes
the name of a clip cut from one of them, and any other video is named for its
group of versions. Under Links the
clip's tab heads that tile "Full video", and the full video's tab heads each
clip's tile with the words the shared settings give as `non_ai_clip_heading`,
which this repo cannot carry; a flick cut from a full video is no clip of it,
so the two say "Trimmed into" and "Trimmed from" as any flick and video do.
Which videos are versions of one scene is
the gallery's own and no record's (his ruling, 2026-12-14: "that should be
something that the database Origenerator browses knows"): a scan gives each new
video of a folder the group of the videos its name is a numbered version of
(`scene_versions.group_the_versions`), a group an item already has is never
worked out again, and the upkeep joins groups whose videos show the same
footage (`join_versions_by_footage`), measuring a few videos a pass. Renaming one here is not built: he is to say
where the name is edited.

Such a video's tab has no settings to show, only a line saying so in the
middle of the space they would fill, and its Action row has no image actions.
Deleting one moves the video itself, and the one it was enhanced from, to the
library's Trash, as deleting a site's video does, and Restore puts both back.
In a Fun Time session a double-click on one, on its tile or on its tab's
Preview, asks Fun Time to play it on the Main Funestra
(`ask_the_main_funestra_to_play`), in Genau when Genau keeps it and in Kino
otherwise, as a double-click on any flick asks Genau there, and no slideshow of the session takes one,
since a session's slideshows play on the Satellites; Standalone, slideshows
hold them like any video.

A video's thumbnails leave out black frames: a long video fades in and out, so
each stretch of it gives the first of a few looks along it that shows
something (`thumbnail.frames_showing_something`), and
`tools/backfill_animated_thumbnails.py` counts and remakes the thumbnails made
before that.

A copy of this app older than the first step never sees these items: every
listing asks only for sources it knows.

## An item keeps its name for good

An item's name ("<folder code> <number>", as its tile shows it) is how the
user finds it, pastes it into an image box and names it to an agent, so the
name `item_numbers` records for an item the first time it is named is its
name for good, and is never worked out again: the code comes from the folder
key recorded then, not from the folder the item reads as now
(`number_items`). A change to a saved workflow name, a folder key, a
signature or a wording moves an item to another folder and renames none;
only an item named for the first time takes the code of the folder it reads
as. That one rule replaced three patches that each kept one kind of item's
name, after the word change of 2026-12-06 renamed every image from a site
and the user answered "an item's name in Origenerator shouldn't be connected
to the picture vs image issue. fix the design of the code" (2026-12-09).
A name is recorded the first time it is shown, a tile still being made
included, so an item named before the image it was made from had landed
keeps that name, and pointing an item at another start image keeps it too
(his ruling, 2026-12-10: "once an item receives a name, it should never
change names ever again"). A run deleted before it made anything was never
an item, so deleting it forgets its number (`Database.delete_generation`).

The database itself holds to that, whichever copy of the app has it open
(`db_schema.hold_every_recorded_name`): a write that would change a recorded name,
or drop the name of an item still there, does nothing. The code alone could not
hold it: on 2026-12-11 a preview from a branch older than the rule opened the
library and renamed items that had been given their old names back the day
before. So a change that means to rename an item lifts that hold and puts it
back in one transaction.

A preview writes to the production library's records, so a branch that
changes how stored rows are read is checked against those records before the
link goes out: count, on a copy of the database, the items whose name, folder
or link the branch's reading would change, and every count above zero is the
user's to rule on before the preview can write it -- except where each change
only brings an item to the way the library is already kept (a duplicate
joined, an item filed where its kind's items are filed): that is the library
made standard, which he has always wanted, so the reply says what changed and
how many, and asks nothing. Asked whether a preview might join a few such
duplicates and file some misfiled images where their site's are, he answered
that the answers were obvious. The ruling he owes is on a change that undoes
something he set or chose.

## A video's filename is not the video

A number once given is never given again (`numbers_given`), so no later video
takes a deleted one's name, but two videos can share a name: in two folders,
or in one folder as an mp4 and a webm. An enhanced version belongs to the
video its name says it was made from, and no file date has a say in that:
rewriting a video's file moves its date and changes nothing else. So a
script is filed in the library's `funscripts` folder, in the folders its video
is in among the items and under its name (`funscript.funscript_of`), where
Evolver's Make funscripts files GoblinScript's, and moves with the video when
the app follows a move. Nothing looks for a script anywhere else: a one-off
copy of scripts by name alone on 2026-09-26 gave a video from April on the
Satellites the script of a June video that had since taken its name.

## A feature the session can reach is half a feature until Fun Time answers it

This app runs two ways — Standalone, and hosted inside a Fun Time session as one
of Fun Time's managed windows — so anything added here that the session touches
has a matching half over there, and the two are one piece of work rather than a
feature and a follow-up. Four shapes it takes: a verb in
`fun_time_bridge.py` (sent by fun_time's dispatch table and its loop branches;
`fun_time_mode.py` declares every line the command file answers and publishes
them in `origenerator_contract.json`, and fun_time publishes every line, launch
flag and headset word it sends here in its `tests/origenerator_expectations.json`,
which `tests/test_fun_time_expectations.py` holds this app to before it ships --
so a line, flag or word fun_time still sends is retired on fun_time's side
first), a switch on the shared HUD in `gui/slideshow_hud.py` (which posts a verb
`fun_time/tests/test_command_registry.py` holds the dispatcher to), the
`--fun-time` argv contract in `fun_time_mode.py` (built by fun_time's
`windows_bridge_startup.py`; that module declares the flags and the window
captions once and publishes them in the same document for the session to
read, and `tests/test_hosted_launch_contract.py` holds the parser and the
windows to what it says), and the offer, slideshow, takeover and session-claim
files a standalone window meets a session through, which both apps write and
read through `app_support.origenerator_handoff` and nothing else, so a change
to them is one change there and a pin both apps move -- written by one app on
its own, every session quietly launches a second copy beside the one already
open, and the copy it missed goes on driving the OSR2 the session is driving
too. The claim is also
a matter of where: a preview keeps a `state/` of its own, so it reads the
claim in the production copy's `state/` as well, which is where every session
writes one; a preview that read only its own went on driving beside Fun Time
(2026-09-26).

One-sided, none of them fails loudly. The OSR2 controls' enhanced-only switch shipped
on the shared side with nothing on fun_time's side answering the verb it posts,
so the button lit and the slideshows played on unchanged — a control that looks live
and does nothing, found by an audit rather than by a red test (bug 90). Pointed
the other way it is worse: a flag this app stops accepting is a flag the session
goes on passing, and the hosted launch dies in argparse before it can log.

The near miss that still counts: writing this side and filing the session's half
as an item for later. Both branches exist before either is pushed; which repo's
queue lands first is the only question, and it is answered by which order leaves
a live session working.

Every copy of this app that can run is a surface too, a preview included, and
a handshake with Fun Time has to work whichever copy of each app is running.
A preview runs its worktree's code with a `state/` of its own, so a file one
app writes into one checkout's `state/` for the other to find reaches only the
copy that runs from there, and a preview that reads only its own goes on
driving the OSR2 beside the session that took the device over. So anything
one app tells the other about the one device, the one library or the one
machine is written to the everyday checkout's `state/`, which previews already
share for their library, and read from there by every copy; and a change to
such a handshake is tried with a preview on each side before it is called
done. The near miss that still counts: a fix that reaches the previews built
after it and says nothing about the ones already handed over, which read only
their own `state/` until their branches are brought up to date.
## Two windows of this app's with launchers of their own

Both are launched from a `.vbs` of their own beside `launch_origenerator.vbs`,
both run the primary's venv with `ORIGENERATOR_BRANCH_SESSION=1`, and both read
and write the LIVE install's library from whichever checkout starts them
(`config.LIBRARY_STATE_DIR`). That last part is deliberate: a branch's own
database is one nobody will ever animate from, so a run of either spent on it
would be lost. `tests/test_the_library_windows_launchers.py` holds both to that.

- `sort_images.vbs` -> `origenerator.action_setter_tool` -- the action setter
  tool for images, a press apiece; a Generate tab's Action row opens it, or the
  one for videos or the one for flicks, on the item it shows. Each walks the
  items of its own type alone (`action_setter.holders`), and the one for
  flicks has a video's buttons and saves on the video side, since a flick's
  actions are a video's. The buttons are the overlay's
  `image_actions` or `video_actions`, and a press saves the actions the button
  stands for, with the checkboxes above them, on the item; which items are
  still waiting and in what order, and what each press does, is
  `action_setter`, and the window is `gui/action_setter_window.py`. Each
  image button wears the user's own drawing, found by `action_drawings` in the
  running copy's own `state/action_drawings/` and then the live install's: his,
  and library subject matter, so
  they are as uncommittable as the button names and live beside the library.
- `default_animation_settings.vbs` -> `origenerator.default_animation_settings` -- settles what each
  animation the overlay's `video_actions.starts_from` lists runs, one at a time,
  against a video the user already kept: a video button from an image button, and
  the same with each of the video buttons' checkboxes, which makes an animation of
  its own (his ruling, 2026-11-06: a box ticked beside an action causes "a
  different type of video to be made"). `animation_samples` finds and orders them,
  `default_animation_settings_session` is the walk, `gui/default_animation_settings_window.py` is the
  window, and what is accepted goes to `animation_settings` -- one set of
  settings per (lane, action, image state) in a file of its own beside the library, which
  `CombineController._curated_combination` asks before the overlay's per-action pin.

  That per-action pin is on its way out, by the user's decision: it answered for a
  whole action whatever the image showed, and it did not animate well enough to
  keep. So nothing new may be built on it or around it -- no editor for it, no
  second place that writes it -- and the end state is settings per (lane, action,
  image state) and nothing else. Until every one of those is settled it stays
  as one thing only: the starting position the window offers for an animation
  nobody ever kept a video of, which is the last place `starting_point` looks.

Neither can answer anything the other has not: an animation's samples are videos
made from images already sorted, so the action setter tool comes first and a fresh
library shows every animation blank.

## The commands in `tools/`, and why each one is not a menu item

Two things live here that the app does not put in front of the user, so a
reader who never opens the folder will not find them. They are named here
because a command nobody can see is one nobody maintains — the base-render
backfill went a whole audit unreferenced by CLAUDE.md, CI, any launcher and any
test, which is how a script comes to re-implement a loop the app already owns.

The pre-publication content guard is no longer among them: it is
`app_support.sanitize`, published once for the family (backlog item 44), and the
harvester that learned its list off the media library is deleted. What is left
is the two hooks that call the guard, below.

- `tools/backfill_base_renders.py` — re-derives the base renders an inline
  enhance threw away, run to completion in one sitting instead of a few rows per
  absence. No `--apply` is a dry run and prints the count per workflow, which is
  the way to ask how much of that backlog is left. Everything it decides about a
  repair it asks `origenerator.base_backfill` — the same module the app's own
  absence path uses, down to the submit-and-wait — so the two cannot answer
  differently. Run it with the app closed; it is one full render per row.
- `tools/backfill_animated_thumbnails.py` — makes the animated thumbnail of every
  finished video that has none, one run from the production checkout: a video is
  not complete until its thumbnail is ready to animate, and the ones from before
  that was so have none. No `--apply` is a dry run that prints the count.
- `tools/give_videos_audio.py` — gives audio to the videos a model made before
  audio was part of making one (`giving_videos_audio.give_audio`), one at a
  time, enhanced ones first, as the section on audio below
  says. No `--apply` is a dry run that reads a copy of the database and prints
  how many are owed audio, how many of those are enhanced, how many have
  been given theirs and how many are left out for their length. `--archive`
  names the folder a video's old audio is kept in before the video gets new
  audio; without it a video that has audio keeps it. `--at-most` stops after
  that many videos. It is a process of its own, never the running app's, it
  can be stopped and started again, and it prints counts alone. Run it from
  the production checkout.
- `tools/speech_worker.py` — the voice: speaks a story's scene lines with
  Qwen3-TTS, one WAV per scene at exactly the scene's length, from a JSON job
  `origenerator.speech` writes. Run by path under the `speech_python` the
  overlay names (Qwen3-TTS's pins would break this app's environment and
  ComfyUI's, so it has one of its own) and never imported by the package, which
  is why it lives here rather than in it: the dependency gate installs exactly
  what pyproject declares, and the voice's torch is not the app's to declare.
  `GenerationJob.start` runs it before a job with lines is submitted.
- `tools/fix_lora_trainer.py` — trains a fix's LoRA in two steps, each run by
  path under the Python that can do it. `crop` cuts each image in that fix's
  folder under `app_data\origenerator\fixes` down to the part with the
  fix's own detector, under the Python ComfyUI runs on, which ComfyUIApp's
  launcher names (`comfyui_python()`): that is the one environment certain to
  read every detector a fix uses, since a fix's detector is ComfyUI's model,
  and a copy of ultralytics anywhere else falls out of step with it -- the training
  environment's could not read a newer detector on 2026-10-21, and the training
  died before it touched an image. `run` is the whole training, started by the
  Train button under the `lora_training_python` the overlay names (sd-scripts'
  pins are not this app's to declare, the same reason as the voice's): it waits
  for the card, starts `crop`, then runs kohya's sd-scripts on the crops in
  rounds, as the look trainer runs musubi, and installs the result in ComfyUI's
  `loras\fixes`, never over a file. A resumed round passes
  `--skip_until_initial_step`, so sd-scripts carries on its own step count and
  its cosine learning rate from the saved state.
- `tools/look_lora_trainer.py` — trains the next version of a look LoRA on
  Krea 2 with musubi-tuner, under the `krea2_training_python` the overlay
  names (musubi's pins are not this app's either), from the Train button beside
  a LoRA row whose pick is one of the overlay's `trainable_loras`
  (`origenerator/look_training.py`). Its steps, each a subcommand on the same
  job file: `prepare` copies the folder's images in as JPEGs named by their
  contents, so an unchanged image keeps its copy and its description across
  trainings; `describe` writes a description beside each new copy with
  Florence-2, in a program of its own so the model leaves the card before the
  training; `dataset` puts the recorded trigger words in front of every
  description, the words the entry's `trigger_words` names (a version's own
  recorded words only when the entry names none); `cache` and `train` run
  musubi's own programs; `install` copies the result beside the newest version
  as `<base> <version>` and never over a file. It prints counts, never a
  description or an image's name.
- `origenerator/training_rounds.py` — what both trainers share, imported by
  path under their own Pythons, so it uses the standard library alone: a
  training runs only while ComfyUI's line has been empty two minutes and the
  card's memory is back, is stopped the moment ComfyUI has a job and resumes
  from its newest saved state, since his own generations come first (his
  rule; on 2026-10-21 a fix's training and ComfyUI fought over the card and
  the training ran out of memory); the result is installed beside its
  versions, and each step leaves its word, a failure's reason included, in the
  run's `status.json`, with `process.json` naming the program, so any launch
  can tell a training still running from one that ended. Both kinds work in
  `state/` (`fix training/<part>`, `lora training/<base>`), outside the
  library, because pCloud turns a state rewritten every few minutes into
  conflicted copies. A training goes on when the app closes, the queue hands
  ComfyUI its jobs while one runs, and the watcher left at closing announces
  its end.
- `tools/card_claim.py` — the command for the one claim on the graphics card (`origenerator/card_claim.py`), the file
  `~/.haglio/graphics_card_claim.json` naming who holds it and its Windows
  pid. Both trainers take it before they use the card and let go when they
  stop, his hand training scripts beside the library take and honor the same
  file, the local model takes it through `graphics_card.wait_for_the_graphics_card`
  for a Request's answer and for the notes on the collection, and a claim
  whose pid has died is stale: two trainings each yielding only to ComfyUI's
  line took the card together on 2026-10-29 and both crawled.
- `tools/open_from_toast.py` — what Windows runs when a toast of
  this app's is clicked, registered as the command for the `origenerator:` link
  every toast carries. It hands the generation to the copy that has the
  library if one is open, a preview included, and starts production
  Origenerator on it if none is; `origenerator.app_link` is all of the
  deciding, and the registering is `Toasts`. Every copy registers the
  production checkout's, his decision (2026-10-18): a toast opened the preview
  that had raised it, and he wants toasts to open production. So a change to
  what this handler decides reaches a click only once it ships, and a preview
  shows only what an open copy does with the item it is handed.
- `tools/record_from_civitai.py` — asks Civitai, by each file's SHA-256, for
  the trigger words and the base model of every installed LoRA missing either,
  and the base model of every model in `checkpoints` and `diffusion_models`
  missing one (what a LoRA row following its Model compares a LoRA's against),
  and writes each one only where it is missing, in `config.TRIGGER_WORDS_PATH`
  and `config.BASE_MODELS_PATH` beside the titles: `[]` and `""` for one
  Civitai does not know, so a later run skips it, and a fix's own LoRAs are
  left out. A file several versions list answers with the version it is the
  main file of. It prints counts, never a name or a word, and ends with how
  many installed LoRAs still have no title, description or page advice. Run
  it from the production checkout, where those paths are the library's files.
- `tools/githooks/` — `pre-commit` and `commit-msg`, both guarding the staged
  tree and the message with `app_support.sanitize`. Each is a shim that finds an
  interpreter which can import it and gets out of the way; neither has a way of
  not running that ends in a zero exit code. `python -m app_support.githooks`
  points `core.hooksPath` here, which is the one step that arms a clone.

A new command here gets a line in this list and a test, or it is invisible by
the time anyone needs it.

## Every AI video gets audio, made from the video itself

A video a model made is to have audio (his ask, 2026-12-05). The ones made
before get theirs from `tools/give_videos_audio.py`, a process of its own
outside the running app, and no job of it ever shows in the Job Queue (his
rulings, 2026-12-06). Genau's flicks are not videos and get none.
`audio_for_videos.owed` says which videos and in what order: a completed
video from any source but `non_ai`, out of Trash, 3 to 15 seconds long, with
a prompt (his ruling: audio made without one did not fit the video), whose
`audio` column says nothing yet; enhanced ones first (the gallery's one
answer to whether an item is enhanced, `gallery.is_enhanced_row`), then
the rest, favorites first within each, and a video that failed once last.

- The audio is MiniMax H3's, shown the video's own frames and asked for the
  audio alone (`workflows/audio_for_video.py`, which no form or dropdown
  offers; `video_audio` holds the arithmetic and the ffmpeg). The model is
  shown one 17-frame step past the video's end where that fits, at the size
  the accepted trials used, with seed 1. Its description is the video's own
  prompt followed by the overlay's `audio_description`, which this repo
  cannot carry.
- The command asks ComfyUI itself (`giving_videos_audio.AskedOfComfyUI`): it
  takes the card's claim, waiting only while a training or the local model
  holds it, and puts one audio job at a time in ComfyUI's queue, where the
  job takes its turn among his own generations, Fun Time open or not (his
  decision, 2026-12-08: he uses Fun Time continuously, and a command that
  waited for an empty queue made nothing).
- The audio is put on the video in place (`video_audio.put_on`): the video
  stream copied, AAC at 192k cut to the video's length with a short fade at
  the end, the tags kept, written under the running copy's `state/audio` and
  moved over the video in one step, with the video's date put back. The item
  stays the same item. A copy of the video in use elsewhere among the
  items that is the same file takes the finished file, and one that differs (an
  enhanced version) gets the same audio put on it; the items are read once
  for the whole run (`library_filing.
  copies_in_use_by_the_name_each_was_made_under`).
- A video that already has audio gets new audio only when the command is
  given a folder to keep the old audio in (`--archive`): the old audio is
  copied out as it is, to `<the video's name> <its prompt id>.mka`, never
  over a file already there, and then replaced.
- The `audio` column is the record: empty for owed, `made`, `failed once`
  for one more try, and `failed`. A video outside 3 to 15 seconds stays
  empty and is passed over by its length.
- Not built yet, each waiting on his word: a new video's audio as the last
  phase of generating it, Enable audio on by default, and writing down a
  video given audio afterward as one generated with Enable audio on.

## A video or flick a model made is enhanced from its plus, as Evolver did it

The plus at a tile's lower right enhances a video or flick a model made the way
Evolver always has (his ask, 2026-12-18): one Topaz encode at Evolver's
settings (`app_support.topaz`), into `<stem>_topaz.mp4` among the enhanced
items, the original untouched, a flick's sound saved beside it. It is a job in
the Job Queue (`TOPAZ_ENHANCEMENT`, run by `VideoEnhancementJob` off the
window's thread), so it takes its turn among his generations and never runs
beside a ComfyUI job of this app or the local model (the card's claim is held
per holder). Nothing is set: the Enhance pane's settings and the switches that
enhance as items arrive stay images' alone. Landing folds it into the video's
row (`evolver_upscale`, `evolver_upscaled_at`, `upscale_provenance`, stamped
as Evolver stamped it), and an encode the app closes on is dropped. That
recorded copy is the only answer to whether such a video is enhanced and what
plays (`gallery.enhanced_copy_of_row`): Evolver no longer makes one, so nothing
looks for `_topaz` files on disk. A site's video is brought in from the
original Evolver files among the originals (`Places.filed_by_site`), so it has
a plus too, and is enhanced at the settings Evolver gave a site's video (the
text-to-video ones where its workflow says so); one brought in from its
enhanced copy before December 2026 keeps that file and is not brought in
again from its original. Videos no model made are still Evolver's to
enhance, which gives their item the enhanced file itself
(`follow_enhanced_copies`).

## This app writes no funscript: GoblinScript makes every video's

A finished video is filed with no funscript. Evolver's Make funscripts has
GoblinScript make one in its next run or two and files it where
`funscript.funscript_of` says, and this app reads and plays it from there (his
decision, 2026-11-22: "Origenerator should not save its own funscript. that
whole feature can be removed"). That took out the back-and-forth motion this
app wrote for each video at a set pace, the sweep that rewrote that motion,
and the Animate workflow's copy of the part of its source video's funscript it
used. So nothing here writes a funscript again, and a video newer than
Evolver's last run moves the OSR2 not at all until GoblinScript's arrives.

## Each Genau flick gets a finale, made while the app is closed

The user asked for a 15-second video for every flick sent down the Genau lane
(2026-11-12), and sending is gone, so every enhanced flick gets one:
the flick's own action with the video checkbox the overlay's
`genau_finale_checkbox` names ticked, animated from the flick's start image
(2026-11-12). "Finale" is the code's word and never his: to him it is that
checkbox's name followed by "video". `flick_finales.queue_finales` makes them
with the rest of the work the app leaves for ComfyUI as it closes, on the
settings Combine would pick for that image and action
(`combine_runs.as_action`, the one place that choice is made), and only where
Combine would offer the action for that image. A finale lands at the top of
All, latest first, like a video he made. The flick's `finale_id` names its finale: a finale
he deletes is not made again (his ruling), a failed one is, and one still being
made when the app opens is dropped and queued again at the next closing
(`drop_finales_in_flight`). It ships switched off (`flick_finales.SWITCHED_ON`,
held there by a test) until he says the image actions and the settings Combine
picks are ready; most images had no actions then, and most actions no good
settings. The flicks Genaumacher cut from real videos are not items here, so
nothing gives them an action, and they get no finale.

## A setting a person can change comes back after a restart

Origenerator keeps every setting a person can change in one place and brings
it back at the next launch, the way Fun Time does. The one place is the
window's session, saved in `state/ui_state.json` through one table,
`SESSION_UI_STATE` in `gui/core.py`: a key, what the view is asked for
on the way out, what it is told on the way back in. A control added without a
line there is forgotten at every launch with nothing failing, which is how
Separate and Together, Images / Videos / Both, the folders left open in the
TOC, the OSR2 controls' Speed, Amp, Center, shape and Human inspired, every
dragged border and each tab's folded sections went unremembered until the
user noticed one of them.

`tests/test_remembered_settings.py` holds the window to it the way Fun
Time's `test_session_resume.py` holds the session: it builds the window,
counts every control a person can set and every press and bar on the
OSR2 controls, and fails on one that neither a key of the table nor its short list
of things that are no setting accounts for. So a new control is finished
when it has its key, or its line there saying why it is no setting -- what is
being searched for, what one image shows, a nudge, and Populate, which
a restart leaves off, since a Populate that came back on by itself
could run unnoticed.

In Fun Time the window draws what Fun Time asks for -- its own borders held
still, Fun Time's device and sound -- and leaves the Standalone choices it
overrides as it found them, so a window handed back, or the next launch in
Standalone, is where he left it. Separate and Together are no such choice:
they are offered in Fun Time too and are one setting wherever the window is,
and a slideshow of both geometries plays there with each geometry on its own
Satellite.

## Every square icon button is one size, Standalone and in Fun Time

A square button that wears only an icon is the size of the Gallery pane
buttons: the HUD's 18 pixels Standalone, and the family's 28 in Fun Time,
where the whole window is drawn at 18/28 and so lands them at 18 on screen.
A new one is made with `square_buttons.square(button)`, which sizes it for
where the window is and sizes it again when Fun Time takes the window or
hands it back; anything else measured beside it (a gap, an icon, a place in
a corner) comes from `square_buttons.landing(length)`. A button sized by a
constant is right in one of the two and wrong in the other, and one sized
like its neighbors copies whatever its neighbors got wrong: Separate and
Together stayed 28 for weeks after the Gallery pane buttons went to 18, and
two buttons added beside them were made 28 to match.
`tests/test_button_sizes.py` builds the window both ways and fails on a
square icon button of any other size, with no kind left out. What sits
beside such a button on a tile (the image or video icon, a video's length)
takes its margin and its scale from the same `landing`. Say "in Fun Time" for this window as
Fun Time shows it, to the user and in anything new here: "a session" is the
user's word for a Claude session, and the older text and code that say "a
Fun Time session" or "hosted" are not to be copied into a message to him.

## Standalone is a two-screen program

Standalone runs on a computer with a Landscape and a Portrait monitor, and
fills both:
Core takes one above the taskbar with no title bar, and a slideshow takes the
other, full screen, for as long as Core is up (his decision, 2026-11-11: "like
Fun Time"). `gui/two_screens.TwoScreens` is the one place that says which
monitor Core is on; Core, the slideshow director and the switch ask it, and
the side is saved as `core_on`. The switch sits in the row beside the app's
name, after the microphone, and answers the spoken "switch". No other
arrangement of monitors is supported: he has never asked for one, and code
for it is taken out (his decision, 2026-12-02), so every test runs on his two
monitors (`tests/his_monitors.py`).

- A slideshow he starts on an item of the geometry of the monitor Core is on
  sends Core to the other monitor (his answer, 2026-11-12). The slideshow the
  app brings up by itself, at launch or handed back from a session, leaves
  Core where it was left.
- Nothing inside that slideshow closes it: "stop slideshow" shows its item in
  Core and leaves it playing. Enter and a double-click on the slide do there
  what they do on a Satellite (his decision, 2026-12-05).
- Core shows no message for what was heard: a slideshow shows it at its top
  center, and in a Fun Time session the Dashboard's log does. The OSR2
  controls are Core's alone, and no slideshow's HUD carries them.
- A Fun Time session places Core and its slideshows itself and has no switch.

## A slideshow's Funestra is a program of its own, never a window of this app's

A Funestra is a window, so this app never runs one inside a window or a
process of its own (`tests/test_funestra_engine_reach.py` holds it to that).
A session hands this app its Satellites' files; Standalone starts the same
program itself, funestra's `python -m funestra.program`
(`gui/funestra_program.py`), and reaches it the same way: the list, the verbs
and the pause flag go out through files under `state/funestras/`, and the
status, the HUD's presses, the keys pressed on the window and its close come
back through them (`gui/on_its_own_funestra.py`). One program is kept started
and waiting for its list from launch, so a slideshow opens at once, and a
closed slideshow ends its program so no file stays held open. The HUD and its
Job Queue reach every Funestra as files (`HudOnFile`, `JobQueueFile`). No test
starts a program: `tests/conftest.py` swaps in `tests/own_funestra_support.py`'s
stand-in, a real Funestra on a fake engine, and a check of the real one runs
silent on a hidden desktop, never on his screen.

## Judging a branch before it lands

Every worktree carries `launch_preview_branch.vbs` (tracked). Double-clicking it
runs THAT worktree's code as its own app instance: the production checkout's
venv, and `ORIGENERATOR_BRANCH_SESSION=1`. Under that flag the app opens the
**production app's own library** — the production checkout's database
(`config.LIBRARY_STATE_DIR`) and the thumbnails and trash kept in the library
itself (`config.RECORDS_DIR`) — so every instance, production
or preview, shows every generation whichever of them made it, and a delete in
one is a delete in all; only the window's own state and logs stay in the
worktree's `state/`. What a preview still leaves to the production app is
ComfyUI's absence work — background experiments and base re-renders, which
would outlive it in a queue only the app that queued them can cancel (see
`origenerator/branch_session.py`). Before handing one over, **copy the
production checkout's `state/ui_state.json` into the worktree's `state/`, every
time**: that is what was open in the gallery, and without it a preview opens on
nothing and reads as a dummy -- which is what a Fun Time session handed him on
2026-09-20, and why fun_time's `--shortcut` now refuses a hosted checkout that
has neither.

Re-copy it and the production checkout's `content.local.json` as the LAST
step before the link goes out, overwriting the worktree's (never `cp -n`), and
then, in a fresh interpreter with no `PYTHONPATH`, see
`content.missing_overlay_keys()` return `()` and import the window chain
(`from origenerator.gui.core import Core`). The import alone passes over an
overlay missing a key, which the launch then refuses: a worktree kept a copy
from before `display_names` existed, and his click on 2026-11-14 got "is
missing 1 key(s) this version needs". `tests/
test_launch_smoke.py` deliberately stands the committed sample in for the
local overlay, because a public checkout has only the sample, so it cannot
see a local overlay the code can no longer read. A copy taken two hours
earlier met exactly that on 2026-09-26 -- the overlay's action list went from a
list to a table of keywords on the machine 23 minutes after the copy, and the
preview died at import with a loading screen that never lifted.

Where the checkouts and the library are (`project_roots`, `library_root`) is
read from `~/.haglio/settings.json` by every copy, previews included, so no
overlay copy can send a preview looking for a primary that isn't there. The
launcher log's `Library: …` line names the path it tried.

A branch that leans on a sibling change that has not landed cannot be judged
through `launch_preview_branch.vbs` alone: that launcher runs the pinned venv,
which holds the siblings at the versions `pyproject.toml` names and nothing
newer. Give such a worktree a launcher of its own in its git-ignored `state/`
that puts the sibling's checkout first on `PYTHONPATH`, the way a hosted
launch already does, and never reinstall the shared venv for a preview, since
other sessions' suites run out of it. Every sibling such a launcher puts on
`PYTHONPATH` comes from a checkout held at the version the branch needs -- the
sibling branch's own worktree for the unlanded change, a worktree at the
pinned tag for any other -- never from a primary checkout, which every landing pulls forward under
the launcher until the link dies on import before a window appears. Where the
sibling change shows nothing by itself (an icon, a helper nothing calls yet),
ship it first, since it ships without asking, and hand the preview over once
this app's pin holds it: then the tracked launcher is enough. A launcher that
names a sibling worktree works only while that folder lasts, and a folder
retired while he holds the link leaves the preview on the installed release
without a word, which is how two new buttons came up wearing the missing-icon
mark. And before
that link goes out, replay the launch's imports under the launcher's own
environment: `tests/test_launch_smoke.py` strips `PYTHONPATH` on purpose, so a
green run of it cannot see what such a launcher loads.

**A preview replaces his production Origenerator; it never runs beside it.** One
copy runs on a library at a time, the way Fun Time runs one session (his call,
2026-09-25): a copy started while another holds the library -- the production one,
another preview, or the one a Fun Time session opened -- says "Another copy of
Origenerator is already running." before its splash, with End other and retry,
which ends that copy and opens this one in its place, beside Dismiss, which
stops (`origenerator/single_instance.py`). A preview he reports as not opening has
most likely met a copy already running, which that message names. A standalone
copy offers itself to Fun Time the moment it has the library, marked as still
starting until its window is up, so a session opened during its splash takes it
over and waits for it rather than starting a second (the offer in
`app_support.origenerator_handoff`). A copy Fun Time opens itself never
refuses, since refusing would leave Fun Time's session with no Origenerator at
all; it is only ever opened when no copy has offered itself.

A change a Fun Time session could show differently gets its hosted half judged
too. A session draws this same window at its own smaller scale, reaches it with
its own keys and spoken commands, and runs code only a hosted window runs, so a
change to a size, to a key or a command, or to hosted-only code owes a Fun Time
launcher beside the standalone one: bigger Gallery pane button icons handed over in a
standalone preview alone were sent back for exactly that. A change that looks
and works the same at any size and in either host, such as taking the dim off a
image under the not-yet-generated line, goes out with the standalone preview
alone; a second launcher would only ask him to accept it twice. When the hosted
half is owed, make a
fun_time worktree on fun_time's current `main`, put your Origenerator worktree's
path in its git-ignored `state/origenerator_dir.txt`, and run
`python -m fun_time.branch_session --shortcut` from it (fun_time's venv, with
`PYTHONPATH` at that worktree); the `Verify <branch>.lnk` it leaves in that
fun_time worktree, at the path it prints, is the second launch link. Bring that
worktree up to fun_time's
`main` again right before every handoff, though it carries no commits: the
launcher writes the session's config with the production fun_time checkout's
current code, so a worktree still on an older `main` dies reading that config
before a window
opens. A key renamed on fun_time's `main` hours earlier did exactly that
(2026-09-13).

The preview is part of delivering any user-facing change, not an extra: the
user judges mergability by clicking through the real app, and skipping the
handoff leaves him "just guessing at whether it's mergable" (his words, from
the session that forced this flow into existence). **It comes BEFORE the pull
request, and his verdict is what opens one** — see Landing below, where opening
a PR here merges the work hands-off within about twenty minutes.
A preview handed over alongside an already-open PR is not a review, it is a
courtesy notice: the queue lands the change while he is still clicking (that is
what happened on #33, 2026-08-13). Three delivery lessons from the session that
forced this flow into existence (2026-08-12):

- **NEVER launch the preview yourself. Hand the link and stop.** Running the vbs
  — `cscript`, `wscript`, `Start-Process`, or a bare `python -m origenerator` —
  puts an app window over whatever he is doing and takes his focus: something
  popping up unannounced, which he closes in irritation, and his production app
  goes with it (both instances I launched and his running app were gone inside two
  minutes, 2026-08-15; he asked for this law by name). Launching is HIS act, on
  his schedule. This overrides the older "launch it once yourself to confirm it
  comes up clean" rule, which is what produced the failure. The pre-handoff
  check is windowless instead: `python -m pytest tests/test_launch_smoke.py`
  replays the launch's whole import phase in a fresh interpreter under the
  launcher's own cwd, with nothing on `PYTHONPATH`, which is precisely what a
  dead icon fails at — and a launcher that breaks past that, he tells you about
  in one line.
  `~/.claude/hooks/block-visible-origenerator.py` blocks the visible launch
  mechanically, so this one does not rest on prose. Same reason his production
  app must never be closed by you — every Origenerator window is a `python` process
  titled "Origenerator", so a title-matched close shuts his app too
  (2026-08-13). The near miss that still counts: launching it "just for a few
  seconds" to read `state\origenerator_launcher.log` — those seconds are the
  window on his screen, and that is the whole failure.
- Hand a launcher link to the vbs FILE itself — never its folder,
  never a shell command, and never any launcher sharing a filename with the
  production app's. The user was once handed the worktree's `launch_origenerator.vbs`
  by that name; he clicked the identically named launcher he runs daily, and a
  whole "still doesn't work" review cycle ran against the OLD app while the fix
  sat unlaunched. `launch_preview_branch.vbs` is named distinctly exactly so
  that cannot recur.
- When "still doesn't work" survives a fix, check WHICH app his runs actually
  hit before debugging further: generation rows land in the `state/` database
  of whichever checkout served them, and their `workflow_version` names the
  code that ran.

## Verify the physical end, not just the suite

Device or UI work is not delivered because tests pass — three rounds of "it
doesn't work" (2026-08-12) came from exactly that gap. Probes that settle it
from a session, no hardware in view: with a slideshow up, stat
`../fun_time/state/osr2_serial_tx.txt` (its mtime moves iff the slideshow's
Funestra program or its Genau went through slot → broker → serial;
`broker_state.txt` says whether the Broker runs); lay a widget out offscreen and read its geometry
— `geometry()`, `sizeHint()`, where a child lands (`mapTo(window, QPoint())`)
once `layout().activate()` has run — never a grab of it, because a grab of
anything showing a generation shows his images and videos, which no agent looks at
(Private Content, in the global engineering law), and the private-content
hook refuses to open a PNG this checkout does not track; and check which
instance the user is running from the launch lines at the top of each state
dir's log — the "main app" can be on pre-merge code.

A script that builds the gallery outside the suite holds the real OSR2 and
the real Origenerator Radio: a slideshow's Funestra program drives the OSR2
through the Broker's slot, and `GalleryView` makes its own
`OrigeneratorRadio` unless it is handed one, and a restored session turns both
back on. A walk through the folder path, run that way on a copy of the
library, moved the device for a fifth of a second twice while the user was
using it, through a key sent to a window that was never shown and activated.
So such a script sends the programs to a port nothing answers on and stops
the radio's start the way `tests/conftest.py` does
(`off_the_machine.keep_off_the_device`), and shows and activates its window
before it sends a key. The near miss that still counts: cutting off
the sound alone, since a restored session brings the OSR2 switch back with
it.

## Landing — GitHub merge queue, not local ff-merge

This repo is public at `github.com/haglio/origenerator` with a merge-queue ruleset on
`main`, so the global "ff-merge into the production checkout under
`.git/agent-merge.lock`" flow does NOT apply here:

- **His verdict on the preview opens the PR — nothing else does.** Opening a
  PR here is not "proposing" the change, it is landing it:
  `.github/workflows/auto-merge.yml` arms auto-merge the moment one opens, and
  the queue merges it hands-off once the gate is green, about twenty minutes
  later. So the order is preview → his word → PR, never PR-and-preview together,
  and never a draft PR: push the branch if it should be visible before he has
  looked.
- **Land through a pull request.** From your worktree: commit, `git fetch origin
  && git rebase origin/main`, `git push -u origin <branch>`, then
  `gh pr create --fill`. Auto-merge arms itself; the queue rebases your PR onto
  `main`, runs the required check, and merges it when green. Don't ff-merge into
  the production checkout, don't push `main` directly, and never force-push `main`.
- **Never merge `main` into your branch, and never collapse its commits into
  one. Always rebase, resolving each conflict in the commit it belongs to.**
  Each commit's message is the record of why, and one commit in place of many
  throws that away. The queue's merge method is REBASE, so a branch carrying merge
  commits is replayed as its *original* commits onto a `main` they were never
  written against: the same conflicts, again, on every attempt, with
  `github-merge-queue` evicting it each time "due to a conflict with the base
  branch". A branch already on origin that a rebase rewrites goes back up under its
  own name with `git push --force-with-lease`; only `main` is never force-pushed.
  The near miss
  that still counts: reaching for `git merge origin/main` because it resolves
  the conflicts *once* instead of once per commit — cheaper today, unlandable
  forever, and it compounds every time `main` moves again (one branch merged
  `main` three times and never landed).
- **`gh pr view` saying `CLEAN` does not mean the queue can land it.**
  `mergeStateStatus` answers whether a *merge* is clean; the queue rebases, and
  those are different questions. Check the one that decides: `git rebase
  origin/main` and see, or read the PR page, which says "This branch cannot be
  rebased due to conflicts" in plain words. One session spent an hour
  re-enqueueing a PR that `gh` called CLEAN and the bot evicted every time,
  because it only ever asked `gh`.
- **The branch is pruned for you when it merges** — this repo has GitHub's
  "automatically delete head branches" on. A branch you abandon without merging
  is still yours to remove: `git push origin --delete <branch>`.
- **The `.git/agent-merge.lock` is retired here** — the GitHub queue serializes.
- **The production updater moves the primary checkout; never pull it or install
  into its venv yourself.** `main` advances only on origin (via the queue), and
  app_support's production updater brings the primary checkout and its venv up
  to it, the libraries it pins first, as soon as nothing of his runs from it;
  every launcher here does the same just before it starts Origenerator. So a change
  reaches him the next time he opens Origenerator, and worktrees update with
  `git rebase origin/main`. A hotfix he asks for goes ahead of that only through
  the hotfixing skill's route, which runs the checks `[tool.haglio.hotfix]` names.
- **A red required check** (`.github/workflows/merge-gate.yml`) can't land.

Everything else in the global CLAUDE.md — work in a worktree, green tests before
you push, clean handoff — still applies.
