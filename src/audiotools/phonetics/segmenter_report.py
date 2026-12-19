"""HTML and text reports for a ClipAnalysis."""

from __future__ import annotations

import base64
import html as _html
import io
import re
from pathlib import Path
from typing import Dict, List, Tuple

import librosa
import numpy as np

from audiotools.phonetics.segment_classifier import _sound_class_text
from audiotools.phonetics.segment_types import HOP_MS, N_FFT, ClipAnalysis
from audiotools.phonetics.vowel_templates import _PROVISIONAL_VOWELS

# ---------- HTML rendering ----------

# Color per category. Muted palette so text stays readable on the bars.
LABEL_COLORS = {
    "SIL": "#d8d8d8",
    "QUIET": "#ececec",
    "VOWEL": "#f2a65a",
    "NASAL": "#9cc2e5",
    "STOP-BURST": "#e07a5f",
    "FRICATIVE": "#c9a0dc",
    "APPROXIMANT": "#a3c9a8",
}


# Fixed plot-area margins (as fractions of the figure). All three visuals
# (waveform, spectrogram, SVG segment bar) use the same left/right fractions
# so time axes line up pixel-for-pixel.
PLOT_LEFT_FRAC = 0.065
PLOT_RIGHT_FRAC = 0.985


def _waveform_png_b64(y: np.ndarray, sr: int, width_px: int = 1200, height_px: int = 140) -> str:
    """Render the time-domain waveform (samples vs time) to a base64 PNG."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    dpi = 100
    fig, ax = plt.subplots(figsize=(width_px / dpi, height_px / dpi), dpi=dpi)
    fig.subplots_adjust(left=PLOT_LEFT_FRAC, right=PLOT_RIGHT_FRAC, top=0.95, bottom=0.22)
    t = np.arange(len(y)) / sr
    ax.plot(t, y, linewidth=0.5, color="#1f4e79")
    ax.axhline(0, color="#888", linewidth=0.4)
    ax.set_xlim(0, len(y) / sr)
    peak = max(1e-4, float(np.max(np.abs(y))))
    ax.set_ylim(-peak * 1.05, peak * 1.05)
    ax.set_ylabel("amplitude")
    ax.set_xlabel("time (s)")
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _spectrogram_png_b64(y: np.ndarray, sr: int, width_px: int = 1200, height_px: int = 320) -> str:
    """Render a log-mel spectrogram to a base64-encoded PNG."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    mel = librosa.feature.melspectrogram(
        y=y,
        sr=sr,
        n_fft=N_FFT,
        hop_length=int(round(HOP_MS * sr / 1000)),
        n_mels=96,
        fmax=sr // 2,
    )
    mel_db = librosa.power_to_db(mel, ref=np.max)

    dpi = 100
    fig, ax = plt.subplots(figsize=(width_px / dpi, height_px / dpi), dpi=dpi)
    fig.subplots_adjust(left=PLOT_LEFT_FRAC, right=PLOT_RIGHT_FRAC, top=0.97, bottom=0.12)
    librosa.display.specshow(
        mel_db,
        sr=sr,
        hop_length=int(round(HOP_MS * sr / 1000)),
        x_axis="time",
        y_axis="mel",
        fmax=sr // 2,
        ax=ax,
        cmap="magma",
    )
    ax.set_ylabel("mel freq")
    ax.set_xlabel("time (s)")
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _segment_bar_svg(res: ClipAnalysis, width_px: int = 1200, height_px: int = 46) -> str:
    """Render segments as an SVG time-aligned bar underneath the spectrogram.

    Matches the plot area of the waveform/spectrogram images (uses the same
    left/right margin fractions) so segments line up with the audio above.
    """
    if res.duration_s <= 0:
        return ""
    plot_x0 = PLOT_LEFT_FRAC * width_px
    plot_w = (PLOT_RIGHT_FRAC - PLOT_LEFT_FRAC) * width_px
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width_px} {height_px}" '
        f'width="{width_px}" height="{height_px}" style="display:block;">'
    ]
    for s in res.segments:
        x = plot_x0 + (s.start_s / res.duration_s) * plot_w
        w = ((s.end_s - s.start_s) / res.duration_s) * plot_w
        color = LABEL_COLORS.get(s.label, "#cccccc")
        tag = s.label
        if s.ipa:
            tag = f"{s.label} /{s.ipa}/"
        # Tooltip has the full stats.
        tooltip_bits = [
            f"{s.start_s:.3f}s - {s.end_s:.3f}s ({s.duration_ms():.0f} ms)",
            tag,
            f"rms={s.rms_db:.1f} dB",
            f"voiced={s.voiced_frac:.2f}",
        ]
        if s.f0_hz > 0:
            tooltip_bits.append(f"F0={s.f0_hz:.0f} Hz")
        if s.f1_hz > 0:
            tooltip_bits.append(f"F1={s.f1_hz:.0f} Hz")
        if s.f2_hz > 0:
            tooltip_bits.append(f"F2={s.f2_hz:.0f} Hz")
        if s.cue_values:
            tooltip_bits.append(
                "burst="
                f"{s.cue_values.get('burst_impulse_db', 0.0):.1f}dB"
                f" preSil={s.cue_values.get('pre_sil_ms', 0.0):.0f}ms"
                f" lag={s.cue_values.get('post_voice_lag_ms', -1.0):.0f}ms"
            )
        if s.cue_failures:
            tooltip_bits.append(f"cue-fail:{','.join(s.cue_failures)}")
        tooltip = _html.escape(" | ".join(tooltip_bits))
        parts.append(
            f'<rect x="{x:.2f}" y="0" width="{w:.2f}" height="{height_px}" '
            f'fill="{color}" stroke="#333" stroke-width="0.5">'
            f"<title>{tooltip}</title></rect>"
        )
        # Only print label text if the bar is wide enough.
        if w > 32:
            label_text = s.ipa if s.ipa else s.label
            parts.append(
                f'<text x="{x + w/2:.2f}" y="{height_px/2 + 4:.2f}" '
                f'text-anchor="middle" font-family="monospace" font-size="12" '
                f'fill="#111">{_html.escape(label_text)}</text>'
            )
    parts.append("</svg>")
    return "".join(parts)


_HTML_STYLE = """
body { font-family: -apple-system, Segoe UI, sans-serif; margin: 2em; color: #222; }
.player { position: fixed; top: 1em; right: 1em; background: #fff;
          border: 1px solid #bbb; border-radius: 6px; padding: 6px 8px;
          box-shadow: 0 2px 6px rgba(0,0,0,0.08); z-index: 10; }
.player audio { display: block; width: 260px; }
h1 { font-size: 1.3em; margin-bottom: 0.2em; }
.meta { color: #555; font-size: 0.9em; margin-bottom: 1em; }
.notes { background: #fff4e6; border-left: 3px solid #e07a5f;
         padding: 0.5em 1em; margin: 0.8em 0; font-size: 0.9em; }
.viz { border: 1px solid #ccc; width: 1200px; }
.legend { font-size: 0.85em; margin: 1em 0; }
.legend span { display: inline-block; padding: 2px 8px; margin-right: 6px;
               border: 1px solid #888; }
table { border-collapse: collapse; font-size: 0.88em; margin-top: 1em; }
th, td { padding: 4px 10px; border-bottom: 1px solid #e0e0e0; text-align: right; }
th { text-align: left; background: #f5f5f5; }
td.label { text-align: left; font-family: monospace; }
.idx a { display: block; padding: 4px 0; }
"""


def format_html(res: ClipAnalysis, y: np.ndarray, sr: int, *, include_player: bool = True) -> str:
    wave_b64 = _waveform_png_b64(y, sr)
    png_b64 = _spectrogram_png_b64(y, sr)
    bar_svg = _segment_bar_svg(res)
    title = _html.escape(Path(res.path).name)
    player_html = ""
    if include_player:
        try:
            wav_b64 = base64.b64encode(Path(res.path).read_bytes()).decode("ascii")
            player_html = (
                '<div class="player">'
                f'<audio controls preload="metadata" '
                f'src="data:audio/wav;base64,{wav_b64}"></audio>'
                "</div>"
            )
        except OSError:
            pass

    meta = (
        f"duration {res.duration_s:.3f}s &middot; "
        f"mean F0 {res.mean_f0_hz:.0f} Hz (±{res.f0_std_hz:.0f}) &middot; "
        f"syllable rate {res.syllable_rate_hz:.2f}/s &middot; "
        f"clipping {res.clipping_ratio*100:.3f}%"
    )

    if res.language in _PROVISIONAL_VOWELS:
        meta += (
            f"<p>Provisional vowel estimates ({_html.escape(res.language)}). "
            "Shared formant targets do not distinguish length or nasalization.</p>"
        )

    notes_html = ""
    if res.artifact_notes:
        items = "".join(f"<li>{_html.escape(n)}</li>" for n in res.artifact_notes)
        notes_html = f'<div class="notes"><strong>artifact hints:</strong><ul>{items}</ul></div>'

    legend = "".join(
        f'<span style="background:{c};">{_html.escape(k)}</span>' for k, c in LABEL_COLORS.items()
    )

    rows = []
    for s in res.segments:
        ipa_cell = f"/{s.ipa}/" if s.ipa else ""
        if s.sound_class:
            ipa_cell += f" — {_sound_class_text(s)}"
        rows.append(
            "<tr>"
            f"<td>{s.start_s:.3f}</td>"
            f"<td>{s.end_s:.3f}</td>"
            f"<td>{s.duration_ms():.0f}</td>"
            f'<td class="label">{_html.escape(s.label)}</td>'
            f'<td class="label">{_html.escape(s.voicing)}</td>'
            f'<td class="label">{_html.escape(s.place)}</td>'
            f'<td class="label">{_html.escape(ipa_cell)}</td>'
            f"<td>{s.rms_db:.1f}</td>"
            f"<td>{s.voiced_frac:.2f}</td>"
            f"<td>{s.f0_hz:.0f}</td>"
            f"<td>{s.f1_hz:.0f}</td>"
            f"<td>{s.f2_hz:.0f}</td>"
            f"<td>{s.flatness:.2f}</td>"
            f"<td>{s.cue_values.get('burst_impulse_db', 0.0):.1f}</td>"
            f"<td>{s.cue_values.get('pre_sil_ms', 0.0):.0f}</td>"
            f"<td>{s.cue_values.get('post_voice_lag_ms', -1.0):.0f}</td>"
            f"<td>{s.cue_values.get('vot_ms','')}</td>"
            f'<td class="label">{_html.escape(", ".join(s.cue_failures))}</td>'
            "</tr>"
        )
    table = (
        "<table>"
        "<thead><tr>"
        "<th>start (s)</th><th>end (s)</th><th>dur (ms)</th>"
        "<th>manner</th><th>voicing</th><th>place</th><th>IPA</th>"
        "<th>rms (dB)</th><th>voiced</th><th>F0</th><th>F1</th><th>F2</th><th>flat</th>"
        "<th>burst dB</th><th>pre-sil ms</th><th>voice lag ms</th><th>VOT ms</th><th>cue failures</th>"
        "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
    )

    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>{title}</title>
<style>{_HTML_STYLE}</style></head>
<body>
{player_html}
<h1>{title}</h1>
<div class="meta">{meta}</div>
{notes_html}
<div class="viz">
<img src="data:image/png;base64,{wave_b64}" width="1200" style="display:block;">
<img src="data:image/png;base64,{png_b64}" width="1200" style="display:block;">
{bar_svg}
</div>
<div class="legend">{legend}</div>
{table}
</body></html>
"""


def format_text(res: ClipAnalysis) -> str:
    lines = [
        f"# {res.path}",
        f"  duration: {res.duration_s:.3f}s  "
        f"mean F0: {res.mean_f0_hz:.0f} Hz (±{res.f0_std_hz:.0f})  "
        f"syllable rate: {res.syllable_rate_hz:.2f}/s  "
        f"clipping: {res.clipping_ratio*100:.2f}%",
    ]
    if res.artifact_notes:
        for n in res.artifact_notes:
            lines.append(f"  ! {n}")
    lines.append("  segments:")
    for s in res.segments:
        tag = s.label
        if s.ipa:
            tag = f"{s.label} /{s.ipa}/"
        axis_bits = []
        if s.voicing:
            axis_bits.append(s.voicing)
        if s.place:
            axis_bits.append(s.place)
        axis = " / ".join(axis_bits)
        if axis:
            tag = f"{tag} ({axis})"
        extras = []
        if s.f0_hz > 0:
            extras.append(f"F0={s.f0_hz:.0f}")
        if s.f1_hz > 0:
            extras.append(f"F1={s.f1_hz:.0f}")
        if s.f2_hz > 0:
            extras.append(f"F2={s.f2_hz:.0f}")
        if s.label in ("STOP-BURST", "FRICATIVE"):
            if "vot_ms" in s.cue_values:
                extras.append(f"VOT={s.cue_values['vot_ms']:.0f}ms")
            extras.append(f"imp={s.cue_values.get('burst_impulse_db', 0.0):.1f}dB")
            extras.append(f"preSil={s.cue_values.get('pre_sil_ms', 0.0):.0f}ms")
            extras.append(f"lag={s.cue_values.get('post_voice_lag_ms', -1.0):.0f}ms")
        if s.cue_failures:
            extras.append(f"cue_fail={','.join(s.cue_failures)}")
        extra = f"  [{', '.join(extras)}]" if extras else ""
        lines.append(
            f"    {s.start_s:6.3f}s - {s.end_s:6.3f}s  "
            f"({s.duration_ms():5.0f} ms)  {tag}{extra}"
        )
    return "\n".join(lines)


# Expected IPA for each calibration vowel group: (nucleus, coda IPA).
# For closed-syllable groups, the coda is part of the group code (e.g. "aeN"
# = /æn/, "ihK" = /ɪk/). Coda "" means open syllable.
_VOWEL_GROUP_IPA: Dict[str, Tuple[str, str]] = {
    "ae": ("æ", "t"),  # bat/cat/hat/mat/rat
    "aeN": ("æ", "n"),  # can/fan/man/pan/tan
    "ah": ("ɑ", "t"),  # cot/hot/pot/rot/taught
    "ay": ("aɪ", ""),  # by/hi/lie/my/pie/sigh/tie/why
    "ey": ("eɪ", ""),  # bay/day/hay/may/pay/ray/say/way
    "ih": ("ɪ", "g"),  # big/pig/rig/wig/zig
    "ihK": ("ɪ", "k"),  # kick/pick/rick/sick/tick
    "iy": ("i", ""),  # bee/he/key/knee/pea/see/tea/we
    "ow": ("oʊ", ""),  # bow/doe/go/low/no/row/so/toe
    "uw": ("u", ""),  # boo/do/moo/shoe/two/who/you/zoo
}

# Expected leading-consonant IPA from word orthography. Mirrors the table
# in qualityreview.consonant_calibration.
_LEADING_IPA: Dict[str, str] = {
    "b": "b",
    "c": "k",
    "d": "d",
    "f": "f",
    "g": "g",
    "h": "h",
    "k": "k",
    "l": "l",
    "m": "m",
    "n": "n",
    "p": "p",
    "r": "ɹ",
    "s": "s",
    "t": "t",
    "w": "w",
    "y": "j",
    "z": "z",
}
# Words whose orthography hides the actual leading phoneme.
_LEADING_OVERRIDES: Dict[str, str] = {
    "knee": "n",
    "shoe": "ʃ",
    "who": "h",
    "why": "w",
}

_VOWEL_FNAME_RE = re.compile(r"^vowel_(?P<group>[a-zA-Z]+)_(?P<word>[a-z]+)__")


def _expected_ipa_for_filename(name: str) -> str:
    """Return the canonical IPA transcription for a calibration clip.

    Returns an empty string for filenames that aren't single-syllable
    calibration clips (e.g. "two_blue_shoes__alloy__take1.wav").
    """
    m = _VOWEL_FNAME_RE.match(name)
    if not m:
        return ""
    group = m["group"]
    word = m["word"]
    nucleus_coda = _VOWEL_GROUP_IPA.get(group)
    if nucleus_coda is None:
        return ""
    nucleus, coda = nucleus_coda
    if word in _LEADING_OVERRIDES:
        onset = _LEADING_OVERRIDES[word]
    else:
        onset = _LEADING_IPA.get(word[0], "")
    return f"{onset}{nucleus}{coda}"


def _write_index(out_dir: Path, entries: List[Tuple[Path, ClipAnalysis]]) -> Path:
    rows = []
    for html_path, res in entries:
        name = Path(res.path).name
        rel = html_path.name
        notes = "; ".join(res.artifact_notes) if res.artifact_notes else ""
        ipa_parts: List[str] = []
        for s in res.segments:
            if s.label in ("SIL", "QUIET"):
                if ipa_parts and ipa_parts[-1] != " ":
                    ipa_parts.append(" ")
            elif s.ipa:
                ipa_parts.append(s.ipa)
        ipa_str = "".join(ipa_parts).strip()
        expected = _expected_ipa_for_filename(name)
        expected_cell = f"/{_html.escape(expected)}/" if expected else "&mdash;"
        rows.append(
            f'<tr><td><a href="{_html.escape(rel)}">{_html.escape(name)}</a></td>'
            f"<td>{res.duration_s:.3f}</td>"
            f"<td>{res.mean_f0_hz:.0f}</td>"
            f"<td>{res.syllable_rate_hz:.2f}</td>"
            f"<td>{len(res.segments)}</td>"
            f'<td class="ipa">{expected_cell}</td>'
            f'<td class="ipa">/{_html.escape(ipa_str)}/</td>'
            f'<td class="label">{_html.escape(notes)}</td></tr>'
        )
    idx = (
        "<!DOCTYPE html><html><head><meta charset='utf-8'><title>segmenter batch</title>"
        f"<style>{_HTML_STYLE} td.ipa {{ font-family: 'Doulos SIL', 'Charis SIL', "
        "'DejaVu Sans', serif; font-size: 1.05em; }}</style></head><body>"
        "<h1>phonetic segmenter &mdash; batch</h1>"
        "<table><thead><tr>"
        "<th>file</th><th>dur (s)</th><th>mean F0</th><th>syll/s</th>"
        "<th># seg</th><th>expected IPA</th><th>got IPA</th><th>notes</th>"
        "</tr></thead><tbody>" + "".join(rows) + "</tbody></table></body></html>"
    )
    idx_path = out_dir / "index.html"
    idx_path.write_text(idx, encoding="utf-8")
    return idx_path
