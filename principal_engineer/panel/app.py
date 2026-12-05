"""Compact native desktop control panel built with Python `tkinter`."""

from __future__ import annotations

import sys
from pathlib import Path

from principal_engineer.panel.controller import FEATURE_LIST, KNOWN_PROVIDERS, PanelController

try:
    import tkinter as tk
    from tkinter import messagebox, ttk
except ImportError:  # pragma: no cover - headless Python builds without Tk
    tk = None  # type: ignore[assignment]
    ttk = None  # type: ignore[assignment]
    messagebox = None  # type: ignore[assignment]


_FEATURE_LABELS = {
    "memory": "Persistent Memory",
    "plan-persistence": "Plan Continuity",
    "discipline": "Engineering Discipline",
    "feasibility-gate": "Feasibility Gate",
    "research": "Web Research (MCP)",
}

_AGENT_LABELS = {
    "antigravity": "Antigravity",
    "claude-code": "Claude Code",
    "codex": "Codex CLI",
}


class PrincipalPanelApp:
    """Three-tab compact desktop panel for Principal Engineer."""

    def __init__(self, root: "tk.Tk", controller: PanelController, scope: str | None = None) -> None:
        self.root = root
        self.ctrl = controller
        self.scope_override = scope
        self.state = self.ctrl.get_state()

        self.root.title("Principal Engineer — Control Panel")
        self.root.geometry("780x600")
        self.root.minsize(700, 520)
        self.root.configure(bg="#11161d")

        self._setup_styles()
        self.agent_vars: dict[tuple[str, str], "tk.BooleanVar"] = {}
        self.strict_var = tk.StringVar(
            value=self.state["config"].get("feasibility_strictness", "usually")
        )
        self.strict_cards: dict[str, tuple["tk.Canvas", int, "tk.Label", "tk.Label | None"]] = {}

        self._build_ui()
        self._refresh_strictness_cards()
        self._refresh_memory()
        self._refresh_status_view()

    def _setup_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TFrame", background="#11161d")
        style.configure("Card.TFrame", background="#18202a")
        style.configure("TLabel", background="#11161d", foreground="#e6edf3", font=("Segoe UI", 10))
        style.configure("Card.TLabel", background="#18202a", foreground="#e6edf3", font=("Segoe UI", 10))
        style.configure("Header.TLabel", background="#11161d", foreground="#ffffff", font=("Segoe UI", 13, "bold"))
        style.configure("Muted.TLabel", background="#18202a", foreground="#94a3b8", font=("Segoe UI", 9))
        style.configure("TNotebook", background="#11161d", borderwidth=0)
        style.configure("TNotebook.Tab", padding=(14, 6), font=("Segoe UI", 10, "bold"))
        style.configure("Accent.TButton", padding=(14, 6), font=("Segoe UI", 10, "bold"))

    def _build_ui(self) -> None:
        outer = ttk.Frame(self.root, padding=14)
        outer.pack(fill="both", expand=True)

        header = ttk.Frame(outer)
        header.pack(fill="x", pady=(0, 10))
        ttk.Label(header, text="Principal Engineer", style="Header.TLabel").pack(side="left")
        ttk.Label(
            header,
            text="Local-first · Zero external dependencies",
            foreground="#94a3b8",
        ).pack(side="right", pady=4)

        self.notebook = ttk.Notebook(outer)
        self.notebook.pack(fill="both", expand=True)

        tab_control = ttk.Frame(self.notebook, padding=10)
        tab_memory = ttk.Frame(self.notebook, padding=10)
        tab_settings = ttk.Frame(self.notebook, padding=10)

        self.notebook.add(tab_control, text="Features & Gate")
        self.notebook.add(tab_memory, text="Memory")
        self.notebook.add(tab_settings, text="Settings & Status")

        self._build_control_tab(tab_control)
        self._build_memory_tab(tab_memory)
        self._build_settings_tab(tab_settings)

    def _build_control_tab(self, parent: "ttk.Frame") -> None:
        cfg = self.state["config"]
        status_agents = self.state["status"]["agents"]

        grid_box = ttk.Frame(parent, style="Card.TFrame", padding=12)
        grid_box.pack(fill="x", pady=(0, 12))

        ttk.Label(grid_box, text="Feature × Agent Matrix", style="Card.TLabel", font=("Segoe UI", 11, "bold")).grid(
            row=0, column=0, sticky="w", pady=(0, 8)
        )

        agents = list(_AGENT_LABELS.keys())
        for col, agent_key in enumerate(agents, start=1):
            info = status_agents.get(agent_key, {})
            badge = info.get("enforcement_mode", "Advisory")
            det = "Detected" if info.get("detected") else "Absent"
            hdr = ttk.Frame(grid_box, style="Card.TFrame")
            hdr.grid(row=0, column=col, padx=12, pady=(0, 6))
            ttk.Label(
                hdr,
                text=_AGENT_LABELS[agent_key],
                style="Card.TLabel",
                font=("Segoe UI", 10, "bold"),
            ).pack()
            ttk.Label(
                hdr,
                text=f"{badge} · {det}",
                style="Muted.TLabel",
            ).pack()

        for row, feat in enumerate(FEATURE_LIST, start=1):
            ttk.Label(
                grid_box,
                text=_FEATURE_LABELS.get(feat, feat),
                style="Card.TLabel",
            ).grid(row=row, column=0, sticky="w", pady=4, padx=(0, 16))
            for col, agent_key in enumerate(agents, start=1):
                agent_cfg = (cfg.get("agents") or {}).get(agent_key, {})
                enabled = bool(agent_cfg.get("enabled")) and (feat in (agent_cfg.get("features") or []))
                var = tk.BooleanVar(value=enabled)
                self.agent_vars[(agent_key, feat)] = var
                cb = tk.Checkbutton(
                    grid_box,
                    variable=var,
                    bg="#18202a",
                    fg="#38bdf8",
                    activebackground="#18202a",
                    selectcolor="#0f172a",
                    highlightthickness=0,
                    bd=0,
                )
                cb.grid(row=row, column=col, pady=4)

        # Soft-rounded vertical 3-option Feasibility Gate Strictness selector.
        gate_box = ttk.Frame(parent, style="Card.TFrame", padding=12)
        gate_box.pack(fill="x", pady=(0, 12))
        ttk.Label(
            gate_box,
            text="Feasibility Gate Strictness",
            style="Card.TLabel",
            font=("Segoe UI", 11, "bold"),
        ).pack(anchor="w", pady=(0, 8))

        options = [
            ("occasionally", "Occasionally", "Ask only on clear impossibility or critical blockers.", False),
            ("usually", "Usually", "Ask on high-risk or costly uncertainties before coding.", True),
            ("always", "Always", "Ask on any uncertainty in assumptions before acting.", False),
        ]
        for key, label_txt, sub_txt, is_rec in options:
            self._create_soft_option(gate_box, key, label_txt, sub_txt, is_rec)

        # Bottom action bar.
        actions = ttk.Frame(parent)
        actions.pack(fill="x", pady=(4, 0))
        self.apply_msg = ttk.Label(actions, text="", foreground="#94a3b8")
        self.apply_msg.pack(side="left")
        ttk.Button(
            actions,
            text="Preview & Apply",
            style="Accent.TButton",
            command=self._on_preview_and_apply,
        ).pack(side="right", padx=(8, 0))
        ttk.Button(actions, text="Save Config", command=self._on_save_only).pack(side="right")

    def _create_soft_option(
        self, parent: "ttk.Frame", key: str, label_txt: str, sub_txt: str, is_recommended: bool
    ) -> None:
        canvas = tk.Canvas(
            parent, height=44, bg="#18202a", highlightthickness=0, cursor="hand2"
        )
        canvas.pack(fill="x", pady=3)
        rect_id = canvas.create_rectangle(2, 2, 700, 42, outline="#334155", width=1, fill="#1e293b")

        row_frame = tk.Frame(canvas, bg="#1e293b", cursor="hand2")
        canvas.create_window(12, 22, window=row_frame, anchor="w")

        title_lbl = tk.Label(
            row_frame,
            text=label_txt,
            font=("Segoe UI", 10, "bold"),
            fg="#f8fafc",
            bg="#1e293b",
            cursor="hand2",
        )
        title_lbl.pack(side="left")

        badge_lbl = None
        if is_recommended:
            # Yellow background with light-yellow text as requested.
            badge_lbl = tk.Label(
                row_frame,
                text="Recommended",
                font=("Segoe UI", 8, "bold"),
                bg="#b45309",
                fg="#fef08a",
                padx=7,
                pady=1,
                cursor="hand2",
            )
            badge_lbl.pack(side="left", padx=(8, 0))

        sub_lbl = tk.Label(
            row_frame,
            text=f" — {sub_txt}",
            font=("Segoe UI", 9),
            fg="#94a3b8",
            bg="#1e293b",
            cursor="hand2",
        )
        sub_lbl.pack(side="left", padx=(6, 0))

        def on_select(_evt=None, k: str = key) -> None:
            self.strict_var.set(k)
            self._refresh_strictness_cards()

        for widget in (canvas, row_frame, title_lbl, sub_lbl, *([badge_lbl] if badge_lbl else [])):
            widget.bind("<Button-1>", on_select)

        canvas.bind(
            "<Configure>",
            lambda e, c=canvas, r=rect_id: c.coords(r, 2, 2, max(100, e.width - 2), 42),
        )
        self.strict_cards[key] = (canvas, rect_id, row_frame, title_lbl, sub_lbl)  # type: ignore[assignment]

    def _refresh_strictness_cards(self) -> None:
        selected = self.strict_var.get()
        for key, items in self.strict_cards.items():
            canvas, rect_id, row_frame, title_lbl, sub_lbl = items  # type: ignore[misc]
            active = key == selected
            fill_bg = "#253244" if active else "#1e293b"
            border = "#facc15" if (active and key == "usually") else ("#38bdf8" if active else "#334155")
            canvas.itemconfigure(rect_id, fill=fill_bg, outline=border, width=2 if active else 1)
            for w in (row_frame, title_lbl, sub_lbl):
                w.configure(bg=fill_bg)

    def _collect_matrix(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for agent_key in _AGENT_LABELS:
            out[agent_key] = [
                feat for feat in FEATURE_LIST if self.agent_vars[(agent_key, feat)].get()
            ]
        return out

    def _save_from_ui(self) -> dict:
        max_req_raw = self.max_req_var.get().strip() if hasattr(self, "max_req_var") else "10"
        max_req = int(max_req_raw) if max_req_raw.isdigit() else 10
        prov = self.provider_var.get() if hasattr(self, "provider_var") else "duckduckgo"
        return self.ctrl.save_config(
            agents_matrix=self._collect_matrix(),
            feasibility_strictness=self.strict_var.get(),
            research_cfg={"provider": prov, "max_requests_per_task": max_req},
            scope=self.scope_override,
        )

    def _on_save_only(self) -> None:
        try:
            self._save_from_ui()
            self.apply_msg.configure(text="Saved config.json", foreground="#4ade80")
        except Exception as exc:
            messagebox.showerror("Save Error", str(exc))

    def _on_preview_and_apply(self) -> None:
        try:
            self._save_from_ui()
            preview = self.ctrl.preview_apply(scope=self.scope_override)
            changes = preview.get("changes", [])
            if not changes:
                messagebox.showinfo("Up to Date", "All enabled agents are already up to date (0 changes).")
                self.apply_msg.configure(text="Already up to date", foreground="#4ade80")
                return

            lines = [f"[{c['agent']}] {c['action']}: {Path(c['target']).name}" for c in changes[:14]]
            if len(changes) > 14:
                lines.append(f"... and {len(changes) - 14} more")
            proceed = messagebox.askyesno(
                "Confirm Apply",
                f"Apply {len(changes)} change(s)?\n\n" + "\n".join(lines),
            )
            if not proceed:
                return
            applied = self.ctrl.apply_changes(scope=self.scope_override)
            self.apply_msg.configure(
                text=f"Applied {len(applied['changes'])} change(s) to {', '.join(applied['installed_agents'])}",
                foreground="#4ade80",
            )
            self._refresh_status_view()
        except Exception as exc:
            messagebox.showerror("Apply Error", str(exc))

    def _build_memory_tab(self, parent: "ttk.Frame") -> None:
        bar = ttk.Frame(parent)
        bar.pack(fill="x", pady=(0, 8))
        self.mem_query = tk.StringVar()
        ttk.Entry(bar, textvariable=self.mem_query, width=28).pack(side="left", padx=(0, 6))
        self.mem_cat = tk.StringVar(value="all")
        ttk.Combobox(
            bar,
            textvariable=self.mem_cat,
            values=["all", "setup_fact", "decision", "lesson", "fact", "research", "auto_capture"],
            state="readonly",
            width=14,
        ).pack(side="left", padx=(0, 6))
        ttk.Button(bar, text="Search", command=self._refresh_memory).pack(side="left")
        ttk.Button(bar, text="Delete Selected", command=self._delete_selected_memory).pack(side="right")
        ttk.Button(bar, text="Promote to Core", command=self._promote_selected_memory).pack(
            side="right", padx=(0, 6)
        )

        cols = ("id", "category", "project", "title", "snippet")
        self.mem_tree = ttk.Treeview(parent, columns=cols, show="headings", height=16)
        for col, width in (("id", 85), ("category", 90), ("project", 95), ("title", 160), ("snippet", 260)):
            self.mem_tree.heading(col, text=col.capitalize())
            self.mem_tree.column(col, width=width, anchor="w")
        self.mem_tree.pack(fill="both", expand=True)

    def _refresh_memory(self) -> None:
        for row in self.mem_tree.get_children():
            self.mem_tree.delete(row)
        cat = None if self.mem_cat.get() == "all" else self.mem_cat.get()
        items = self.ctrl.search_memory(query=self.mem_query.get().strip(), category=cat, limit=25)
        for item in items:
            self.mem_tree.insert(
                "",
                "end",
                values=(
                    item.get("id", ""),
                    item.get("category", ""),
                    item.get("project", ""),
                    item.get("title", ""),
                    item.get("snippet", ""),
                ),
            )

    def _delete_selected_memory(self) -> None:
        sel = self.mem_tree.selection()
        if not sel:
            return
        vals = self.mem_tree.item(sel[0], "values")
        if vals and messagebox.askyesno("Delete Memory", f"Delete '{vals[3]}'?"):
            self.ctrl.delete_memory(str(vals[0]))
            self._refresh_memory()

    def _promote_selected_memory(self) -> None:
        sel = self.mem_tree.selection()
        if not sel:
            return
        vals = self.mem_tree.item(sel[0], "values")
        try:
            self.ctrl.promote_to_core(str(vals[3]), str(vals[4]), project=str(vals[2]))
            messagebox.showinfo("Promoted", f"Added '{vals[3]}' to core memory.")
        except Exception as exc:
            messagebox.showerror("Core Memory Full", str(exc))

    def _build_settings_tab(self, parent: "ttk.Frame") -> None:
        cfg_res = self.state["config"].get("research") or {}
        res_box = ttk.Frame(parent, style="Card.TFrame", padding=12)
        res_box.pack(fill="x", pady=(0, 12))

        ttk.Label(res_box, text="Optional Web Research Settings", style="Card.TLabel", font=("Segoe UI", 11, "bold")).grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 8)
        )
        ttk.Label(res_box, text="Provider:", style="Card.TLabel").grid(row=1, column=0, sticky="w", pady=4)
        self.provider_var = tk.StringVar(value=str(cfg_res.get("provider") or "duckduckgo"))
        ttk.Combobox(
            res_box, textvariable=self.provider_var, values=list(KNOWN_PROVIDERS), state="readonly", width=16
        ).grid(row=1, column=1, sticky="w", padx=8)

        ttk.Label(res_box, text="Max requests / task:", style="Card.TLabel").grid(row=2, column=0, sticky="w", pady=4)
        self.max_req_var = tk.StringVar(value=str(cfg_res.get("max_requests_per_task", 10)))
        ttk.Entry(res_box, textvariable=self.max_req_var, width=8).grid(row=2, column=1, sticky="w", padx=8)

        ttk.Label(res_box, text="API key (exa/brave/tavily):", style="Card.TLabel").grid(row=3, column=0, sticky="w", pady=4)
        self.api_key_var = tk.StringVar()
        ttk.Entry(res_box, textvariable=self.api_key_var, show="*", width=26).grid(row=3, column=1, sticky="w", padx=8)
        ttk.Button(res_box, text="Save Key", command=self._on_save_key).grid(row=3, column=2, padx=4)

        self.status_box = tk.Text(
            parent, height=12, bg="#0f172a", fg="#cbd5e1", relief="flat", font=("Consolas", 9), padx=10, pady=8
        )
        self.status_box.pack(fill="both", expand=True)

    def _on_save_key(self) -> None:
        prov = self.provider_var.get()
        if prov == "duckduckgo":
            messagebox.showinfo("Keyless Provider", "DuckDuckGo does not require an API key.")
            return
        self.ctrl.save_search_key(prov, self.api_key_var.get())
        self.api_key_var.set("")
        self._refresh_status_view()
        messagebox.showinfo("Saved", f"Updated key for {prov} inside secrets.json.")

    def _refresh_status_view(self) -> None:
        st = self.ctrl.get_state()
        status = st["status"]
        res = st["research_stats"]
        keys = ", ".join(f"{k}={'set' if v else 'unset'}" for k, v in st["key_presence"].items())
        lines = [
            f"Data directory:   {status['data_dir']}",
            f"Python runtime:   {status['python_executable']} ({status['python_detail']})",
            f"SQLite FTS5:      {status['fts5_enabled']}",
            f"Drift files:      {len(status['drift_files'])}",
            f"Research cache:   {res['cached_entries']} entries | {res['total_requests']} requests",
            f"API keys:         {keys}",
        ]
        self.status_box.configure(state="normal")
        self.status_box.delete("1.0", "end")
        self.status_box.insert("1.0", "\n".join(lines))
        self.status_box.configure(state="disabled")


def launch_panel(
    repo_root: str | Path,
    data_dir: str | Path,
    project_dir: str | Path,
    scope: str | None = None,
) -> int:
    """Launch the native desktop control panel window."""
    if tk is None:
        print("Error: Python tkinter is unavailable in this environment.", file=sys.stderr)
        return 1
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        print(f"Error: Cannot open desktop window ({exc}).", file=sys.stderr)
        return 1

    ctrl = PanelController(repo_root, data_dir=data_dir, project_dir=project_dir)
    PrincipalPanelApp(root, ctrl, scope=scope)
    root.mainloop()
    return 0
