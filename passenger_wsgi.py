import os
import sys

# Add your project's directory to the sys.path
# (If your passenger_wsgi.py is in the same directory as manage.py, this is fine)
sys.path.insert(0, os.path.dirname(__file__))

# Tell Django where your settings file is
os.environ['DJANGO_SETTINGS_MODULE'] = 'core.settings'

# Import the Django WSGI application
from core.wsgi import application
