"""The web page and the liveness check."""

from flask import Blueprint, render_template

from .. import services
from ..web import ok

bp = Blueprint('pages', __name__)


@bp.get('/')
def index():
    # No probing here: the page loads instantly and fetches /api/pis itself.
    return render_template('index.html', preview=False)


@bp.get('/preview')
def preview():
    """The Devices page with pretend devices (one per cart, and a Test cart with every button).
    Every API call is answered in the browser (static/js/preview.js): nothing is sent to a Pi."""
    return render_template('index.html', preview=True)


@bp.get('/api/health')
def service_health():
    """Liveness check for Docker / deploy tools. Touches nothing slow."""
    return ok(auth_required=bool(services.settings.api_token))
