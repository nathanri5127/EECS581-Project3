"""
Description:
Application entry point. Creates and configures the Flask
application, initializes database functionality, registers
blueprints, and configures user authentication.

Responsibilities:
- Create Flask application instance
- Initialize SQLAlchemy and Flask-Migrate
- Configure Flask-Login
- Register application blueprints
- Start the web server

Dependencies:
- Flask
- Flask-Migrate
- Flask-Login
- SQLAlchemy
"""

from flask import Flask
from flask_migrate import Migrate
from flask import redirect, url_for # used to set the default directory to the dashboard - Nathan Richardson
from werkzeug.middleware.proxy_fix import ProxyFix
from extensions import db
from routes.auth import auth_bp
from routes.dashboard import dashboard_bp
from routes.patterns import patterns_bp # added by Fabrizio Falcon
from routes.upload import upload_bp
from routes.analysis import analysis_bp
from routes.goals import goals_bp # Req 30 - Maxwell Phachanla


app = Flask(__name__)

app.config.from_object(
    "config.Config"
)

# Req 23: on the live site the app sits behind the host's HTTPS proxy.
# ProxyFix trusts one proxy's X-Forwarded-* headers, so Flask knows the
# request came in over https:// (needed for the secure session cookie).
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

db.init_app(app)

migrate = Migrate(app, db)

app.register_blueprint(auth_bp)

app.register_blueprint(dashboard_bp) # added by Fabrizio Falcon

app.register_blueprint(patterns_bp)

app.register_blueprint(upload_bp)

app.register_blueprint(analysis_bp)

app.register_blueprint(goals_bp)

from flask_login import LoginManager
login_manager = LoginManager()

login_manager.init_app(app)

login_manager.login_view = ("auth.login")

from models.user import User

#loads user from database for flask-login
@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

#12/13/2026 Set the default directry to the dashboard - Nathan Richardson
@app.route("/")
def index():
    return redirect(url_for("dashboard.dashboard"))  # blueprint.function_name

#disables users being able to access dashboard after logging out, by preventing caching of pages
@app.after_request
def add_header(response):
    response.headers["Cache-Control"] = (
        "no-store, no-cache, must-revalidate, max-age=0"
    )
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response

if __name__ == "__main__":
    app.run(
        debug=False
    )