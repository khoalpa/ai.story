"""On-demand full-resolution viewer for Video Studio."""
from __future__ import annotations

import json
from base64 import b64encode
from html import escape
from io import BytesIO
from pathlib import Path

import streamlit as st
from PIL import Image, ImageOps
from streamlit import runtime

Slides = list[tuple[Path, str]]


@st.cache_data(max_entries=128, show_spinner=False)
def _thumbnail(path: Path, modified_ns: int) -> bytes:
    with Image.open(path) as image:
        image.thumbnail((640, 400))
        buffer = BytesIO()
        ImageOps.exif_transpose(image).convert("RGB").save(buffer, "JPEG", quality=88)
        return buffer.getvalue()


def gallery_data(slides: Slides, key: str) -> str:
    """Register media once per gallery. The browser requests only the selected URL."""
    manager = runtime.get_instance().media_file_mgr
    items = []
    for index, (path, timing) in enumerate(slides):
        url = ""
        try:
            with Image.open(path) as image:
                data: str | bytes
                mime = Image.MIME.get(image.format)
                if mime in ("image/png", "image/jpeg", "image/webp", "image/gif"):
                    data = str(path)
                else:
                    buffer = BytesIO()
                    ImageOps.exif_transpose(image).convert("RGBA").save(buffer, "PNG")
                    data, mime = buffer.getvalue(), "image/png"
                url = manager.add(data, mime, f"video-photo-{key}-{index}")
        except (OSError, ValueError, Image.DecompressionBombError):
            pass  # Keep the position so navigation can continue past a missing file.
        items.append([path.name, timing, url])
    return escape(json.dumps(items, ensure_ascii=False))


def image_preview(slides: Slides, index: int, key: str, caption: str,
                  *, gallery: str | None = None) -> None:
    path = slides[index][0]
    try:
        thumbnail = _thumbnail(path, path.stat().st_mtime_ns)
    except (OSError, ValueError, Image.DecompressionBombError):
        st.warning(f"Không thể đọc {path.name}")
        return
    if gallery is None:
        gallery = gallery_data(slides, key)
    title, _, times = caption.partition("\n")
    label = f"<strong>{escape(title)}</strong><br>{escape(times)}" if times else escape(title)
    st.html(
        f'<button type="button" class="ais-photo" title="Phóng to" data-slides="{gallery}" data-index="{index}" '
        f'aria-label="Xem ảnh lớn · {escape(path.name)}" aria-haspopup="dialog">'
        f'<img alt="" src="data:image/jpeg;base64,{b64encode(thumbnail).decode()}"></button>'
        f'<div class="ais-caption">{label}</div>' + _LIGHTBOX,
        unsafe_allow_javascript=True,
    )


_LIGHTBOX = """
<style>
.ais-photo { display:block; width:100%; padding:0; border:none; background:none;
    cursor:zoom-in; border-radius:10px; transition:filter .15s,box-shadow .15s }
.ais-photo img { display:block; width:100%; border-radius:inherit }
.ais-photo:hover,.ais-photo:focus-visible { filter:brightness(1.06); box-shadow:0 0 0 2px #4285db }
.ais-caption { font-size:.875rem; line-height:1.5; margin-top:.6rem; overflow-wrap:anywhere }
.ais-view { width:94vw; max-width:94vw; height:92dvh; max-height:92dvh; margin:auto;
    background:#14171d; color:white; padding:12px; border:0; border-radius:14px }
.ais-view[open] { display:flex; flex-direction:column; gap:10px }
.ais-view::backdrop { background:#000b }
.ais-view nav { display:flex; gap:6px; flex-wrap:wrap; justify-content:center }
.ais-view button { background:#323947; color:white; border:none; border-radius:7px; padding:6px 12px; cursor:pointer }
.ais-view button:hover,.ais-view button[aria-pressed=true] { background:#285cbb }
.ais-view section { flex:1; min-height:0; overflow:auto; overscroll-behavior:contain;
    background:#090b0f; display:flex; touch-action:none; cursor:grab }
.ais-view section:active { cursor:grabbing }
.ais-view img { margin:auto; flex:none; max-width:none; max-height:none; height:auto; user-select:none }
.ais-view footer { text-align:center; font-size:14px; overflow-wrap:anywhere }
</style>
<script>
(() => {
  const trigger = document.currentScript.parentElement.querySelector('button.ais-photo');
  trigger.title = 'Phóng to · Enter';
  trigger.addEventListener('click', event => {
    event.stopPropagation();
    const slides = JSON.parse(trigger.dataset.slides);
    let index = Number(trigger.dataset.index), zoom = 0, drag, img;
    const dialog = document.createElement('dialog');
    dialog.className = 'ais-view';
    dialog.setAttribute('aria-label', 'Xem ảnh lớn');
    const nav = document.createElement('nav');
    const frame = document.createElement('section');
    const info = document.createElement('footer');
    info.setAttribute('aria-live', 'polite');
    dialog.append(nav, frame, info);
    const controls = new Map();
    function button(text, action) {
      const b = document.createElement('button');
      b.type = 'button';
      b.textContent = text;
      b.onclick = action;
      nav.append(b);
      return b;
    }
    function scale(value, x = frame.clientWidth/2, y = frame.clientHeight/2) {
      zoom = value;
      controls.forEach((b,k) => b.setAttribute('aria-pressed', String(k === zoom)));
      if (!img.naturalWidth) return;
      const old = img.getBoundingClientRect(), area = frame.getBoundingClientRect();
      const u = (area.left+x-old.left)/(old.width || 1);
      const v = (area.top+y-old.top)/(old.height || 1);
      img.style.width = zoom ? img.naturalWidth * zoom + 'px' : 'auto';
      img.style.maxWidth = img.style.maxHeight = zoom ? 'none' : '100%';
      frame.scrollLeft = img.width*u-x;
      frame.scrollTop = img.height*v-y;
    }
    function show(step) {
      index = (index+step+slides.length)%slides.length;
      const [name,timing,url] = slides[index];
      const title = (index+1)+'/'+slides.length+' · '+name;
      info.textContent = title+' · Đang tải…';
      const next = img = new Image();
      next.draggable = false;
      next.alt = name;
      frame.replaceChildren(next);
      next.onload = () => {
        if (next !== img) return;
        info.textContent = [title, img.naturalWidth+' × '+img.naturalHeight+' px', timing].filter(Boolean).join(' · ');
        scale(zoom);
        frame.scrollLeft = (img.width-frame.clientWidth)/2;
        frame.scrollTop = (img.height-frame.clientHeight)/2;
      };
      next.onerror = () => {
        if (next !== img) return;
        next.remove();
        info.textContent = title+' · Không thể mở ảnh';
      };
      if (url) next.src = url; else next.onerror();
    }
    if (slides.length > 1) {
      button('← Ảnh trước', () => show(-1));
      button('Ảnh tiếp theo →', () => show(1));
    }
    for (const z of [0,.5,1,1.5,2])
      controls.set(z, button(z ? z*100+'%' : 'Vừa màn hình', () => scale(z)));
    button('Đóng ×', () => dialog.close());
    dialog.onkeydown = e => {
      e.stopPropagation();
      if (['ArrowLeft','ArrowRight'].includes(e.key) && slides.length > 1) {
        e.preventDefault();
        show(e.key === 'ArrowLeft' ? -1 : 1);
      }
    };
    frame.addEventListener('wheel', e => {
      e.preventDefault();
      if (!img.naturalWidth) return;
      const r = frame.getBoundingClientRect();
      const value = img.width/img.naturalWidth * (e.deltaY < 0 ? 1.15 : 1/1.15);
      scale(Math.max(.05,Math.min(5,value)),e.clientX-r.left,e.clientY-r.top);
    }, {passive:false});
    frame.onpointerdown = e => {
      if (e.button !== 0) return;
      frame.setPointerCapture(e.pointerId);
      drag = [e.clientX+frame.scrollLeft,e.clientY+frame.scrollTop];
    };
    frame.onpointermove = e => {
      if (drag) frame.scrollTo(drag[0]-e.clientX,drag[1]-e.clientY);
    };
    frame.onlostpointercapture = () => drag = null;
    dialog.onclose = () => {
      dialog.remove();
      trigger.focus({preventScroll:true});
    };
    document.body.append(dialog);
    dialog.showModal();
    show(0);
  });
})();
</script>
"""
