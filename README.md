# voice-to-invoice

A backend for field service businesses. A technician records a voice note after a job,
and it becomes a job report and invoice that a person checks before it goes out.

Stage 1: companies, roles, customers, price list and jobs.

```bash
pip install -r requirements-dev.txt
cp .env.example .env && set -a && . ./.env && set +a
python manage.py migrate
python manage.py runserver
pytest
```
