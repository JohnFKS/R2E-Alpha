"""可视化 Web 层。"""

from .dashboard import DashboardState, serve
from .html_report import render_html, save_html
from .review_report import render_review_html, save_review_html

__all__ = [
    "DashboardState", "render_html", "render_review_html",
    "save_html", "save_review_html", "serve",
]
