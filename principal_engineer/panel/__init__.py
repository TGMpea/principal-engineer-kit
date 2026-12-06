"""Local web control panel package (stdlib HTTP server bound to 127.0.0.1, see D016)."""

from principal_engineer.panel.controller import FEATURE_LIST, STRICTNESS_OPTIONS, PanelController

__all__ = ["FEATURE_LIST", "PanelController", "STRICTNESS_OPTIONS"]
