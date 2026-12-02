#!/usr/bin/env bash
# One-command start: installs requirements, creates the database, loads demo data, starts the server.
set -e
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo
python manage.py runserver
