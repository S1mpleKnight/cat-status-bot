(() => {
  const input = document.querySelector("#image-input");
  const panel = document.querySelector("#crop-panel");
  const stage = document.querySelector("#crop-stage");
  const picture = document.querySelector("#crop-image");
  const zoom = document.querySelector("#crop-zoom");
  const preview = document.querySelector("#crop-preview");
  const status = document.querySelector("#crop-status");
  const form = document.querySelector("#cat-form");
  if (!input || !panel || !stage || !picture || !zoom || !preview || !form) {
    return;
  }

  const state = {
    naturalWidth: 0,
    naturalHeight: 0,
    scale: 1,
    minScale: 1,
    offsetX: 0,
    offsetY: 0,
    dragging: false,
    lastX: 0,
    lastY: 0,
    objectUrl: "",
    applied: false,
  };

  function stageSize() {
    return stage.clientWidth;
  }

  function clampOffsets() {
    const size = stageSize();
    const drawWidth = state.naturalWidth * state.scale;
    const drawHeight = state.naturalHeight * state.scale;
    state.offsetX = Math.min(0, Math.max(size - drawWidth, state.offsetX));
    state.offsetY = Math.min(0, Math.max(size - drawHeight, state.offsetY));
  }

  function render() {
    clampOffsets();
    picture.style.width = `${state.naturalWidth * state.scale}px`;
    picture.style.height = `${state.naturalHeight * state.scale}px`;
    picture.style.transform = `translate(${state.offsetX}px, ${state.offsetY}px)`;
  }

  function currentCrop() {
    const size = stageSize();
    const side = Math.max(1, Math.round(size / state.scale));
    const left = Math.max(0, Math.round(-state.offsetX / state.scale));
    const top = Math.max(0, Math.round(-state.offsetY / state.scale));
    return {
      left: Math.min(left, state.naturalWidth - side),
      top: Math.min(top, state.naturalHeight - side),
      side: Math.min(side, state.naturalWidth, state.naturalHeight),
    };
  }

  function drawPreview(crop) {
    const canvas = preview;
    const context = canvas.getContext("2d");
    canvas.width = 512;
    canvas.height = 512;
    context.clearRect(0, 0, 512, 512);
    context.drawImage(
      picture,
      crop.left,
      crop.top,
      crop.side,
      crop.side,
      0,
      0,
      512,
      512,
    );
  }

  function setStatus(text) {
    if (status) {
      status.textContent = text;
    }
  }

  function applyCrop() {
    if (!state.naturalWidth) {
      return Promise.resolve();
    }
    const crop = currentCrop();
    drawPreview(crop);
    return new Promise((resolve, reject) => {
      preview.toBlob((blob) => {
        if (!blob) {
          reject(new Error("crop failed"));
          return;
        }
        const file = new File([blob], "sticker.png", { type: "image/png" });
        const transfer = new DataTransfer();
        transfer.items.add(file);
        input.files = transfer.files;
        state.applied = true;
        setStatus("Кадр выбран. При сохранении картинка станет 512×512 и уменьшится по весу.");
        resolve();
      }, "image/png");
    });
  }

  function openImage(file) {
    if (state.objectUrl) {
      URL.revokeObjectURL(state.objectUrl);
    }
    state.objectUrl = URL.createObjectURL(file);
    picture.onload = () => {
      state.naturalWidth = picture.naturalWidth;
      state.naturalHeight = picture.naturalHeight;
      panel.hidden = false;
      const size = stageSize() || 320;
      state.minScale = size / Math.min(state.naturalWidth, state.naturalHeight);
      state.scale = state.minScale;
      zoom.min = String(state.minScale);
      zoom.max = String(state.minScale * 3);
      zoom.step = "0.01";
      zoom.value = String(state.scale);
      state.offsetX = (size - state.naturalWidth * state.scale) / 2;
      state.offsetY = (size - state.naturalHeight * state.scale) / 2;
      state.applied = false;
      render();
      drawPreview(currentCrop());
      setStatus("Подвиньте фото и приблизьте его, затем сохраните кота.");
    };
    picture.src = state.objectUrl;
  }

  input.addEventListener("change", () => {
    const file = input.files && input.files[0];
    if (!file) {
      return;
    }
    if (state.applied && file.name === "sticker.png") {
      return;
    }
    state.applied = false;
    openImage(file);
  });

  zoom.addEventListener("input", () => {
    const size = stageSize();
    const previous = state.scale;
    const next = Number(zoom.value);
    const centerX = (size / 2 - state.offsetX) / previous;
    const centerY = (size / 2 - state.offsetY) / previous;
    state.scale = next;
    state.offsetX = size / 2 - centerX * next;
    state.offsetY = size / 2 - centerY * next;
    state.applied = false;
    render();
    drawPreview(currentCrop());
  });

  stage.addEventListener("pointerdown", (event) => {
    state.dragging = true;
    state.lastX = event.clientX;
    state.lastY = event.clientY;
    stage.setPointerCapture(event.pointerId);
  });

  stage.addEventListener("pointermove", (event) => {
    if (!state.dragging) {
      return;
    }
    state.offsetX += event.clientX - state.lastX;
    state.offsetY += event.clientY - state.lastY;
    state.lastX = event.clientX;
    state.lastY = event.clientY;
    state.applied = false;
    render();
  });

  stage.addEventListener("pointerup", () => {
    state.dragging = false;
    drawPreview(currentCrop());
  });

  form.addEventListener("submit", (event) => {
    if (!state.naturalWidth || state.applied || panel.hidden) {
      return;
    }
    event.preventDefault();
    applyCrop()
      .then(() => form.submit())
      .catch(() => {
        setStatus("Не получилось обрезать картинку. Выберите файл ещё раз.");
      });
  });
})();
