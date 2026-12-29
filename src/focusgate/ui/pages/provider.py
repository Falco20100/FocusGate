"""AI Provider settings page: preset, URL, key, model, input mode, Test Connection."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...core.models import PRESETS, ProviderConfig
from ..widgets import Card, PageHeader, Toggle, form_row


class ProviderPage(QWidget):
    def __init__(self, ctrl, parent=None) -> None:
        super().__init__(parent)
        self.ctrl = ctrl
        self.setObjectName("page")
        self._prev_preset = "ollama"
        self._testing = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 22, 28, 14)
        outer.setSpacing(12)
        outer.addWidget(PageHeader(
            "AI Provider",
            "Any provider works: local Ollama, llama.cpp or LM Studio, or a cloud API. "
            "All model calls go through tinyllm.",
        ))

        # The page is taller than a small window: scroll instead of squashing the fields.
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("scrollContent")
        root = QVBoxLayout(content)
        root.setContentsMargins(0, 0, 8, 8)
        root.setSpacing(14)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        card = Card("Provider and model")
        form = card.body

        self.preset_combo = QComboBox()
        for key, preset in PRESETS.items():
            self.preset_combo.addItem(preset.label, key)
        self.preset_combo.currentIndexChanged.connect(self._preset_changed)
        form.addWidget(form_row("Provider", self.preset_combo))

        self.base_url = QLineEdit()
        self.base_url_row = form_row(
            "Base URL", self.base_url,
            "Address of the local server or proxy. Leave empty for the official cloud API.",
        )
        form.addWidget(self.base_url_row)

        key_row = QHBoxLayout()
        key_row.setSpacing(6)
        self.api_key = QLineEdit()
        self.api_key.setEchoMode(QLineEdit.Password)
        key_row.addWidget(self.api_key, 1)
        self.show_key_btn = QPushButton("Show")
        self.show_key_btn.setCheckable(True)
        self.show_key_btn.setFixedWidth(72)
        self.show_key_btn.toggled.connect(self._toggle_key_visible)
        key_row.addWidget(self.show_key_btn)
        self.clear_key_btn = QPushButton("Remove saved key")
        self.clear_key_btn.clicked.connect(self._clear_key)
        key_row.addWidget(self.clear_key_btn)
        key_row_widget = QWidget()
        key_row_widget.setLayout(key_row)
        key_row.layout().setContentsMargins(0, 0, 0, 0)
        self.key_form_row = form_row("API key", key_row_widget, "")
        form.addWidget(self.key_form_row)
        self.key_status = QLabel("")
        self.key_status.setObjectName("hint")
        self.key_status.setWordWrap(True)
        form.addWidget(self.key_status)

        self.model = QLineEdit()
        form.addWidget(form_row(
            "Model name", self.model,
            "Examples: llama3.2, qwen2.5vl:7b (Ollama, vision), qwen-plus or qwen3-235b-a22b (Qwen / DashScope), "
            "gpt-4o-mini, claude-3-5-haiku-latest, gemini-2.0-flash. Type the exact model name your API uses.",
        ))

        row = QHBoxLayout()
        row.setSpacing(14)
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Auto (pick from the model name)", "auto")
        self.mode_combo.addItem("Vision: send a downscaled screenshot", "vision")
        self.mode_combo.addItem("OCR: read screen text, then ask (text-only models)", "ocr")
        self.mode_combo.addItem("Window title only (lowest detail)", "title")
        mode_widget = QWidget()
        mode_layout = QVBoxLayout(mode_widget)
        mode_layout.setContentsMargins(0, 0, 0, 0)
        mode_layout.addWidget(self.mode_combo)
        row.addWidget(mode_widget, 3)

        self.timeout = QSpinBox()
        self.timeout.setRange(5, 180)
        self.timeout.setSuffix(" s")
        row.addWidget(form_row("Timeout per call", self.timeout), 1)
        form.addLayout(row)

        hint = QLabel(
            "Screenshots are never written to disk. They are downscaled in memory and sent only "
            "to the provider selected here. With a local provider, nothing leaves this PC."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        form.addWidget(hint)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.test_btn = QPushButton("Test Connection")
        self.test_btn.setObjectName("primary")
        self.test_btn.clicked.connect(self._test)
        buttons.addWidget(self.test_btn)
        self.save_btn = QPushButton("Save settings")
        self.save_btn.clicked.connect(self._save)
        buttons.addWidget(self.save_btn)
        buttons.addStretch(1)
        form.addLayout(buttons)

        self.result_label = QLabel("")
        self.result_label.setWordWrap(True)
        self.result_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.result_label.hide()
        form.addWidget(self.result_label)

        root.addWidget(card)

        # ---------------------------------------------------------- second opinion
        fb_card = Card(
            "Second opinion (optional)",
            "When the first model is not sure (sure: false), FocusGate asks this model once. "
            "If the second model is sure, its verdict is used. Otherwise the check stays unknown: nothing closes.",
        )
        fb_form = fb_card.body
        self.fb_enabled = Toggle(False)
        fb_form.addWidget(form_row("Use a second-opinion model", self.fb_enabled))
        self.fb_preset = QComboBox()
        for key, preset in PRESETS.items():
            self.fb_preset.addItem(preset.label, key)
        self.fb_preset.currentIndexChanged.connect(self._fb_preset_changed)
        fb_form.addWidget(form_row("Second-opinion provider", self.fb_preset))
        self.fb_base_url = QLineEdit()
        fb_form.addWidget(form_row("Second-opinion base URL", self.fb_base_url, "Leave empty to use the provider default."))
        self.fb_model = QLineEdit()
        fb_form.addWidget(form_row(
            "Second-opinion model", self.fb_model,
            "Examples: qwen-plus for DashScope, gpt-4o-mini, or a local vision model.",
        ))
        fb_key_row = QHBoxLayout()
        fb_key_row.setSpacing(6)
        self.fb_key = QLineEdit()
        self.fb_key.setEchoMode(QLineEdit.Password)
        fb_key_row.addWidget(self.fb_key, 1)
        self.fb_clear_key = QPushButton("Remove saved key")
        self.fb_clear_key.clicked.connect(self._clear_fb_key)
        fb_key_row.addWidget(self.fb_clear_key)
        fb_key_w = QWidget()
        fb_key_w.setLayout(fb_key_row)
        fb_key_row.setContentsMargins(0, 0, 0, 0)
        fb_form.addWidget(form_row("Second-opinion API key", fb_key_w, ""))
        self.fb_key_status = QLabel("")
        self.fb_key_status.setObjectName("hint")
        self.fb_key_status.setWordWrap(True)
        fb_form.addWidget(self.fb_key_status)
        root.addWidget(fb_card)
        root.addStretch(1)

        self.ctrl.test_finished.connect(self._on_test_ok)
        self.ctrl.test_failed.connect(self._on_test_fail)
        self.load_from_config()

    # ------------------------------------------------------------------ load
    def load_from_config(self) -> None:
        p = self.ctrl.config.provider
        self._prev_preset = p.preset
        self.preset_combo.blockSignals(True)
        idx = self.preset_combo.findData(p.preset)
        if idx >= 0:
            self.preset_combo.setCurrentIndex(idx)
        self.preset_combo.blockSignals(False)
        self._apply_preset_ui(p.preset, fill_url=False)
        self.base_url.setText(p.base_url)
        self.model.setText(p.model)
        mi = self.mode_combo.findData(p.input_mode)
        if mi >= 0:
            self.mode_combo.setCurrentIndex(mi)
        self.timeout.setValue(p.timeout_s)
        self.api_key.clear()
        self.fb_enabled.setChecked(bool(p.fallback_enabled))
        fb_idx = self.fb_preset.findData(p.fallback_preset)
        if fb_idx >= 0:
            self.fb_preset.setCurrentIndex(fb_idx)
        self.fb_base_url.setText(p.fallback_base_url)
        self.fb_model.setText(p.fallback_model)
        self.fb_key.clear()
        self._update_key_status()

    def _fb_preset_changed(self, _index: int) -> None:
        key = self.fb_preset.currentData()
        preset = PRESETS.get(key)
        if preset is not None:
            self.fb_base_url.setPlaceholderText(preset.base_url or "Provider default endpoint")
            self.fb_model.setPlaceholderText(preset.model_placeholder)
            if not self.fb_model.text().strip() or self.fb_model.text().strip() in [p.model_placeholder for p in PRESETS.values()]:
                self.fb_model.setText(preset.model_placeholder)
        self._update_key_status()

    def _clear_fb_key(self) -> None:
        self.ctrl.clear_fallback_key()
        self.fb_key.clear()
        self._update_key_status()
        self._show_result("Second-opinion API key removed.", ok=True)

    def _apply_preset_ui(self, key: str, fill_url: bool = True) -> None:
        preset = PRESETS[key]
        if fill_url:
            self.base_url.setText(preset.base_url)
        self.base_url.setPlaceholderText(preset.base_url or "Provider default endpoint")
        self.model.setPlaceholderText(preset.model_placeholder)
        if not self.model.text().strip() or self.model.text().strip() == PRESETS[self._prev_preset].model_placeholder:
            self.model.setText(preset.model_placeholder)
        if preset.needs_key:
            self.api_key.setPlaceholderText("Paste your API key here")
        elif preset.is_local:
            self.api_key.setPlaceholderText("Not needed for local providers")
        else:
            self.api_key.setPlaceholderText("API key if your server needs one")
        self.key_form_row.setVisible(True)

    def _preset_changed(self, _index: int) -> None:
        key = self.preset_combo.currentData()
        self._apply_preset_ui(key, fill_url=True)
        self._prev_preset = key
        self._update_key_status()

    def _update_key_status(self) -> None:
        saved = self.ctrl.secrets.has_api_key()
        preset = PRESETS[self.preset_combo.currentData()]
        if saved:
            self.key_status.setText(
                "A key is saved and encrypted with Windows DPAPI for this Windows user. "
                "Leave the field empty to keep it, or type a new key to replace it."
            )
            self.clear_key_btn.setEnabled(True)
        else:
            self.key_status.setText(
                "No key saved yet." if preset.needs_key
                else "No key saved. This provider does not need one unless you set one."
            )
            self.clear_key_btn.setEnabled(False)
        fb_saved = self.ctrl.secrets.has_fallback_key()
        self.fb_key_status.setText(
            "A second-opinion key is saved and encrypted. Leave the field empty to keep it."
            if fb_saved else "No second-opinion key saved yet."
        )
        self.fb_clear_key.setEnabled(fb_saved)

    def _toggle_key_visible(self, shown: bool) -> None:
        self.api_key.setEchoMode(QLineEdit.Normal if shown else QLineEdit.Password)
        self.show_key_btn.setText("Hide" if shown else "Show")

    def _clear_key(self) -> None:
        self.ctrl.clear_api_key()
        self.api_key.clear()
        self._update_key_status()
        self._show_result("Saved API key removed.", ok=True)

    # ------------------------------------------------------------------ collect
    def _collect_provider(self) -> ProviderConfig | None:
        try:
            return ProviderConfig(
                preset=self.preset_combo.currentData(),
                base_url=self.base_url.text().strip(),
                model=self.model.text().strip(),
                input_mode=self.mode_combo.currentData(),
                timeout_s=int(self.timeout.value()),
                fallback_enabled=bool(self.fb_enabled.isChecked()),
                fallback_preset=self.fb_preset.currentData(),
                fallback_base_url=self.fb_base_url.text().strip(),
                fallback_model=self.fb_model.text().strip(),
            )
        except Exception as exc:
            self._show_result(str(exc), ok=False)
            return None

    def _effective_key(self) -> str:
        typed = self.api_key.text().strip()
        if typed:
            return typed
        return self.ctrl.secrets.get_api_key()

    # ------------------------------------------------------------------ test
    def _test(self) -> None:
        if self._testing:
            return
        provider = self._collect_provider()
        if provider is None:
            return
        if not provider.model:
            self._show_result("Enter a model name first.", ok=False)
            return
        self._testing = True
        self.test_btn.setEnabled(False)
        self.test_btn.setText("Testing...")
        self._show_result("Sending a test request through tinyllm. Local models can take 10-30 seconds.", ok=None)
        self.ctrl.test_connection_async(provider, self._effective_key())

    def _on_test_ok(self, result: dict) -> None:
        self._testing = False
        self.test_btn.setEnabled(True)
        self.test_btn.setText("Test Connection")
        sample = result.get("sample", {})
        verdict = "on-task" if sample.get("on_task") else "distracted"
        self._show_result(
            f"Connection OK in {result.get('latency_ms', 0) / 1000:.1f} s.\n"
            f"Model: {result.get('model')}  |  Input mode: {result.get('mode')}\n"
            f"Sample answer: {verdict}, category '{sample.get('category')}', "
            f"confidence {sample.get('confidence')}. \"{sample.get('evidence', '')}\"",
            ok=True,
        )

    def _on_test_fail(self, error: str) -> None:
        self._testing = False
        self.test_btn.setEnabled(True)
        self.test_btn.setText("Test Connection")
        self._show_result(f"Connection failed.\n{error}", ok=False)

    def _show_result(self, text: str, ok: bool | None) -> None:
        self.result_label.setText(text)
        if ok is True:
            style = "background: #DCFCE7; color: #166534; border-radius: 8px; padding: 10px 12px;"
        elif ok is False:
            style = "background: #FEE2E2; color: #991B1B; border-radius: 8px; padding: 10px 12px;"
        else:
            style = "background: #E0F2FE; color: #075985; border-radius: 8px; padding: 10px 12px;"
        self.result_label.setStyleSheet(style)
        self.result_label.show()

    # ------------------------------------------------------------------ save
    def _save(self) -> None:
        provider = self._collect_provider()
        if provider is None:
            return
        if not provider.model:
            self._show_result("Enter a model name first.", ok=False)
            return
        key = self.api_key.text()
        ok, message = self.ctrl.save_provider(provider, key, self.fb_key.text())
        self.api_key.clear()
        self.fb_key.clear()
        self.show_key_btn.setChecked(False)
        self._update_key_status()
        self._show_result(message, ok=ok)
