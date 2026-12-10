"""可视化 Web 层。"""

from .dashboard import DashboardState, serve
from .html_report import render_html, save_html

__all__ = ["DashboardState", "render_html", "save_html", "serve"]
