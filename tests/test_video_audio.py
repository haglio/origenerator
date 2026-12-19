from __future__ import annotations

import os
from pathlib import Path

import pytest
from app_support.video_probe import NoAnswer, Prober

from origenerator import video_audio
from origenerator.video_audio import Look, Wording


@pytest.mark.parametrize(("seconds", "frames"), [(5.0, 141), (3.0, 90), (14.4, 362), (15.0, 362)])
def test_the_model_is_shown_one_step_past_the_videos_end_while_that_still_fits(seconds, frames):
    assert video_audio.frames_for(seconds) == frames


@pytest.mark.parametrize("seconds", [3.0, 4.1, 7.77, 10.0, 12.5, 15.0])
def test_the_frames_shown_are_a_count_the_model_takes_and_no_more_than_its_longest(seconds):
    frames = video_audio.frames_for(seconds)

    assert (frames - 5) % 17 == 0
    assert frames <= 362
    assert frames >= min(seconds * video_audio.FPS, 362 - 16)


@pytest.mark.parametrize(("size", "shown_at"), [((1280, 720), (1024, 576)), ((480, 832), (576, 1024))])
def test_the_model_is_shown_the_video_at_about_six_tenths_of_a_megapixel(size, shown_at):
    assert video_audio.size_for(*size) == shown_at


def test_the_description_follows_the_videos_own_prompt():
    wording = Wording(description="The wind is heard.", soundscape="Wind.")

    assert video_audio.described(" A red kite flies. ", wording) == (
        "integrated_multimodal_description: A red kite flies. The wind is heard.\n\n"
        "overall_soundscape: Wind.\n\n"
        "non_diegetic_music: N/A")


class _Ran:
    def __init__(self, says: str = "", fails: bool = False):
        self.asked: list[list[str]] = []
        self._says, self._fails = says, fails

    def __call__(self, args: list[str]) -> str:
        self.asked.append(args)
        if self._fails:
            raise video_audio.DidNotRun(args[0])
        if "-f" in args and args[0] == "ffmpeg":
            Path(args[-1]).write_bytes(b"written by ffmpeg")
        return self._says


def _probed(asked: list, *, size: bytes = b"480,832\n", seconds: bytes = b"5.0\n",
            audio: bytes = b"") -> Prober:
    says = {"v:0": size, "format=duration": seconds, "a": audio}

    class Recording(Prober):
        def run(self, command):
            asked.append(list(command))
            return next(said for named, said in says.items() if named in command)

    return Recording(0)


def test_a_look_at_a_video_asks_only_for_named_fields_and_never_for_its_tags(tmp_path):
    asked: list = []

    look = video_audio.look_at(tmp_path / "kite.mp4", prober=_probed(asked))

    assert [command[command.index("-show_entries") + 1] for command in asked] == [
        "stream=width,height:stream_tags=rotate", "format=duration", "stream=codec_type"]
    assert look == Look(seconds=5.0, width=480, height=832, has_audio=False)


def test_a_video_with_an_audio_stream_is_seen_to_have_audio(tmp_path):
    look = video_audio.look_at(tmp_path / "kite.mp4", prober=_probed([], audio=b"audio\n"))

    assert look.has_audio


@pytest.mark.parametrize("unread", [{"size": b""}, {"seconds": b"N/A\n"}])
def test_a_video_whose_size_or_length_cannot_be_read_gives_no_answer(tmp_path, unread):
    with pytest.raises(NoAnswer):
        video_audio.look_at(tmp_path / "kite.mp4", prober=_probed([], **unread))


def test_the_frames_the_model_is_shown_are_the_videos_own_at_its_rate_and_size(tmp_path):
    ran = _Ran()
    look = Look(seconds=5.0, width=480, height=832, has_audio=False)

    shown = video_audio.frames_to_show(tmp_path / "kite.mp4", look, tmp_path / "work" / "kite frames",
                                       run=ran)

    assert ran.asked == [[
        "ffmpeg", "-v", "error", "-y", "-i", str(tmp_path / "kite.mp4"), "-an", "-map_metadata", "-1",
        "-vf", "fps=24,scale=576:1024,tpad=stop_mode=clone:stop_duration=2",
        "-frames:v", "141", "-c:v", "mpeg4", "-q:v", "2", "-pix_fmt", "yuv420p", "-f", "mp4",
        str(tmp_path / "work" / "kite frames")]]
    assert shown == video_audio.Shown(tmp_path / "work" / "kite frames", frames=141, width=576,
                                      height=1024)


def _a_video(tmp_path, made_at: int = 1_700_000_000):
    video = tmp_path / "library" / "kite_00001_.mp4"
    video.parent.mkdir()
    video.write_bytes(b"silent video")
    os.utime(video, (made_at, made_at))
    return video


def test_audio_is_put_on_a_video_in_its_own_place_with_its_frames_and_tags_kept(tmp_path):
    video, ran = _a_video(tmp_path), _Ran()

    video_audio.put_on(video, tmp_path / "audio.flac", seconds=5.0, work=tmp_path / "work", run=ran)

    written = tmp_path / "work" / "kite_00001_.partial.audio"
    assert ran.asked == [[
        "ffmpeg", "-v", "error", "-y", "-i", str(video), "-i", str(tmp_path / "audio.flac"),
        "-map", "0:v:0", "-map", "1:a:0", "-map_metadata", "0", "-movflags", "use_metadata_tags",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-af", "afade=t=out:st=4.850:d=0.15",
        "-shortest", "-f", "mp4", str(written)]]
    assert video.read_bytes() == b"written by ffmpeg"
    assert not written.exists()


def test_a_video_given_audio_keeps_the_date_it_was_made(tmp_path):
    video = _a_video(tmp_path, made_at=1_700_000_000)

    video_audio.put_on(video, tmp_path / "audio.flac", seconds=5.0, work=tmp_path / "work", run=_Ran())

    assert video.stat().st_mtime == 1_700_000_000


def test_a_video_whose_audio_could_not_be_put_on_is_left_as_it_was(tmp_path):
    video = _a_video(tmp_path)

    with pytest.raises(video_audio.DidNotRun):
        video_audio.put_on(video, tmp_path / "audio.flac", seconds=5.0, work=tmp_path / "work",
                           run=_Ran(fails=True))

    assert video.read_bytes() == b"silent video"
    assert list((tmp_path / "work").iterdir()) == []


def test_a_video_held_open_is_left_as_it_was_and_nothing_is_left_behind(tmp_path):
    video = _a_video(tmp_path)

    def held(_written, _video):
        raise PermissionError("held open")

    with pytest.raises(PermissionError):
        video_audio.put_on(video, tmp_path / "audio.flac", seconds=5.0, work=tmp_path / "work",
                           run=_Ran(), replace=held)

    assert video.read_bytes() == b"silent video"
    assert list((tmp_path / "work").iterdir()) == []


def test_the_wording_is_the_overlays_and_never_this_repos():
    assert video_audio.the_wording() == Wording(
        description="Every sound the video shows is heard, close and clear. Nobody speaks.",
        soundscape="A quiet room.")


def test_a_videos_old_audio_is_kept_as_it_is_in_a_file_of_its_own(tmp_path):
    video, ran = _a_video(tmp_path), _Ran()
    kept = tmp_path / "archive" / "kite_00001_ a video.mka"

    video_audio.keep_the_audio_of(video, kept, run=ran)

    assert ran.asked == [["ffmpeg", "-v", "error", "-y", "-i", str(video), "-vn", "-map", "0:a:0",
                          "-c:a", "copy", "-f", "matroska", f"{kept}.partial"]]
    assert kept.read_bytes() == b"written by ffmpeg"
    assert not Path(f"{kept}.partial").exists()


_FLICK = "items/enhanced/flicks/2D/portrait/AI/origenerator/Alpha_Loop/loop_00001__topaz.mp4"


def _a_flick(tmp_path) -> Path:
    flick = tmp_path / _FLICK
    flick.parent.mkdir(parents=True)
    flick.write_bytes(b"flick")
    return flick


def test_an_enhanced_flick_with_sound_has_it_saved_where_genau_plays_it_from(tmp_path):
    flick, ran = _a_flick(tmp_path), _Ran()

    video_audio.save_the_sound_it_lacks(flick, run=ran, prober=_probed([], audio=b"audio\n"))

    sound = tmp_path / "audio/non_trash/flicks/2D/portrait/AI/origenerator/Alpha_Loop/loop_00001_.mp3"
    assert sound.read_bytes() == b"written by ffmpeg"
    assert [asked[-3:] for asked in ran.asked] == [["-f", "mp3",
                                                    str(sound.with_name("loop_00001_.partial.mp3"))]]


def test_a_flick_whose_sound_is_saved_or_that_has_none_is_left_as_it_is(tmp_path):
    flick, ran = _a_flick(tmp_path), _Ran()

    video_audio.save_the_sound_it_lacks(flick, run=ran, prober=_probed([], audio=b""))

    assert ran.asked == []
