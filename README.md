# MDCU Connect LINE OA Backend

## Run locally with Docker (recommended)

Runs Django, Celery worker, MySQL and Redis together. You only need Docker Desktop.

1. Copy the environment template and fill in the LINE values
```bash
cp .env.example .env
```

2. Start everything
```bash
docker compose -f docker-compose.dev.yml up --build
```

3. Open http://localhost:8000/admin/

Notes
- Code changes reload Django automatically. After changing Celery tasks, restart the worker:
```bash
docker compose -f docker-compose.dev.yml restart worker
```
- Without `EMAIL_HOST_USER`, emails are printed in the worker logs instead of being sent.
- If port 8000 or 3306 is already used on your machine, change `WEB_HOST_PORT` / `DB_HOST_PORT` in `.env`.
- Run Django commands inside the container, e.g. create an admin user:
```bash
docker compose -f docker-compose.dev.yml exec web python manage.py createsuperuser
```
- Stop: `docker compose -f docker-compose.dev.yml down` (add `-v` to also delete the local database)

## Set up project locally (without Docker)

### Prerequisite
- Python
- MySQL
- Cloudflare

### Set up backend service
1. On your terminal, navigate to the desired workspace and clone the project
```bash
git clone git@github.com:docchula/mdcuconnect-lineoa-backend.git
```

2. Navigate to project directory
```bash
cd mdcuconnect-lineoa-backend
```

3. Create a virtual environment for python
```bash
python3 -m venv venv
```

4. Activate the Environment
```bash
source venv/bin/activate
```

5. Install dependencies
```bash
python3 -m pip install -r requirements_dev.txt
```

6. Install pre-commit
```bash
pre-commit install
```

7. Copy environtment template file `.env.example` to `.env` file

### Set up database
1. Create a new MySQL database
```sql
CREATE DATABASE <DB_NAME> CHARACTER SET utf8mb4 COLLATE utf8mb4_bin;
```

2. Create a user with password
```sql
CREATE USER '<DB_USER>'@'localhost' IDENTIFIED BY '<DB_PASSWORD>';
```

3. Grant privileges on the database to your user
```sql
GRANT ALL PRIVILEGES ON <DB_NAME>.* TO '<DB_USER>'@'localhost';
FLUSH PRIVILEGES;
```

4. Update `.env`
```bash
DB_NAME=<DB_NAME>
DB_USERNAME=<DB_USER>
DB_PASSWORD=<DB_PASSWORD>
DB_HOST=localhost
DB_PORT=3306
```

### Set up LINE OA
1. Go to https://account.line.biz/login and login with your LINE account

2. On the left menu bar, create a new OA

3. After created account, click on `Chat` tab, it will navigate you to `Response settings` page, then click on `Messaging API settings` and click enable. It will ask you to create a new provider

4. After created provider, you will see `Channel ID` and `Channel Secret`, update your `.env` according to the values

5. Click on `LINE Developers Console` and select the provider you just created, then create a new Messaging API channel

6. In Messaging API channel, click on `Messaging API` tab and scroll down to the bottom, you will see the `Channel access token`

7. Click `Issue` and copy the token to `LINE_CHANNEL_ACCESS_TOKEN` in `.env`

### Set up cloudflare tunnel for webhook url
1. On your terminal, run the backend service
```bash
python3 manage.py runserver
```
the service should run on http://localhost:8000 or http://127.0.0.1:8000

2. On another terminal, run
```bash
cloudflared tunnel --url http://localhost:8000
```
you should see the quick tunnel url. For example: https://combination-grades-track-thesaurus.trycloudflare.com

3. Copy the quick tunnel url and paste it in LINE OA webhook url, also append `/webhook/callback/` at the end of the quick tunnel url. For example: https://combination-grades-track-thesaurus.trycloudflare.com/webhook/callback/

4. At this point, you should be able to interact with the LINE OA

### Run celery
1. Open a new terminal and active the environment

2. Run the following command:
```bash
celery -A website worker -l info
```
#-----------------------------------------------
#Task 3 
Background task for email verification use celery and redis
Celery>>Task queue
Redis>>Message Broker


1.**local setup
'''bash
source venv/Scripts/activate
pip install -r requirements.txt

2.setup env. (gmail app password as EMAIL_HOST_PASSWORD)
DB_NAME=
DB_USERNAME=
DB_PASSWORD=
DB_HOST=
DB_PORT=

LINE_CHANNEL_ID=
LINE_CHANNEL_SECRET=
LINE_CHANNEL_ACCESS_TOKEN=

REDIS_HOST=redis://localhost:6379

LIFF_URL=

# Public URL of this backend, used in the email verification link
BASE_URL=http://localhost:8000

# ====== Email setting ======
EMAIL_HOST=smtp.gmail.com
EMAIL_PORT=587
EMAIL_HOST_USER=
EMAIL_HOST_PASSWORD=
EMAIL_USE_TLS=TRUE

3.run redis 
install and set up docker for redis 

docker run -d -p 6379:6379 --name redis-mdcu redis

4.run celery worker
(new terminal)
'''bash
celery -A website worker --loglevel=info --pool=threads 

5.Django shell 
'''bash

python manage.py shell
-> test without database and celery
 send_mail(
    subject="Test Email",
    message="Hello from Django",
    from_email=settings.EMAIL_HOST_USER,
    ["your_email@gmail.com"],
    fail_silently=False
    )

-> test with database 
python manage.py migrate
python manage.py shell

from django.contrib.auth import get_user_model
from django.core.mail import send_mail
from django.conf import settings

User = get_user_model()
user = User.objects.first()

print(user)
-->(('user name'))
print(user.email)
-->(('first user email'))

from website.tasks import send_verification_email_task
send_verification_email_task.delay(recipient_email=user.email,subject="test email",content="hello!")

#-------------------------------------------------------------------------------------
## Deploy to the faculty server

The server runs stacks with Portainer (Podman) behind Traefik, which handles HTTPS for
`mdcuconnect.docchula.com`. `docker-compose.yml` is the production stack: `web` (gunicorn,
runs migrations on start), `worker` (Celery) and `redis`. The database is the server's MariaDB.

The frontend (separate repo) uses the same domain. Traefik sends these paths to this
backend and everything else to the frontend, so the frontend must not use them:

| Path | Used for |
|---|---|
| `/api/` | API for the LIFF frontend |
| `/webhook/` | LINE webhook |
| `/admin/` | Django admin |
| `/static/` | Django admin CSS/JS |

The frontend's Traefik rule should be only ``Host(`mdcuconnect.docchula.com`)``.
Same domain means no CORS setup is needed.

### 1. Create the database (first time only)
SSH into the server, open MariaDB (`sudo mariadb`) and run:
```sql
CREATE DATABASE mdcuconnect CHARACTER SET utf8mb4 COLLATE utf8mb4_bin;

-- Accept request from containers IP only
CREATE USER 'mdcuconnect'@'10.89.0.0/255.255.0.0' IDENTIFIED BY '<DB_PASSWORD>';
GRANT ALL PRIVILEGES ON mdcuconnect.* TO 'mdcuconnect'@'10.89.0.0/255.255.0.0';
```
- `10.89.0.0/255.255.0.0` is the containers' network on the server. Do not use
  `localhost`: the app connects from a container, not from the server itself.
- `<DB_PASSWORD>` must be very unguessable (as measured by zxcvbn). Create it with a password
  generator such as Bitwarden or Proton Pass. Avoid `\` and `'` in it, as they break the SQL
  string. Never commit it; enter it only in Portainer.

Check the result:
```sql
SHOW GRANTS FOR 'mdcuconnect'@'10.89.0.0/255.255.0.0';
```
It should list ``GRANT ALL PRIVILEGES ON `mdcuconnect`.*``.

### 2. Create the stack in Portainer (first time only)
1. Stacks → Add stack → Repository, point it to this repo and `docker-compose.yml`
2. Add the environment variables (Portainer saves them as `stack.env`):
```
DEBUG=false
SECRET_KEY=<new random value, see below>
ALLOWED_HOSTS=mdcuconnect.docchula.com
CSRF_TRUSTED_ORIGINS=https://mdcuconnect.docchula.com

DB_NAME=mdcuconnect
DB_USER=mdcuconnect
DB_PASSWORD=<password from step 1>
DB_HOST=161.200.107.178
DB_PORT=3306

REDIS_HOST=redis://redis:6379

LINE_CHANNEL_ID=
LINE_CHANNEL_SECRET=
LINE_CHANNEL_ACCESS_TOKEN=
LIFF_URL=
LINE_LOGIN_CHANNEL_ID=<Channel ID of the LINE Login channel that has the LIFF app>

EMAIL_HOST=smtp.resend.com
EMAIL_PORT=587
EMAIL_USE_TLS=true
EMAIL_HOST_USER=resend
EMAIL_HOST_PASSWORD=<Resend API key>
DEFAULT_FROM_EMAIL=MDCU Connect <noreply@mdcuconnect.docchula.com>

BASE_URL=https://mdcuconnect.docchula.com
```
Emails are sent through Resend, where `mdcuconnect.docchula.com` is the verified domain.
`DEFAULT_FROM_EMAIL` must be an address on that domain, otherwise Resend rejects it
(403 domain mismatch). Create a separate API key for this project with sending access only.
Sent emails can be checked at https://resend.com/emails.

Generate `SECRET_KEY` (never reuse a key that has been in git):
```bash
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```
3. Deploy, then set the LINE webhook URL to `https://mdcuconnect.docchula.com/webhook/callback/`

### 3. Update to a new version
Stacks → this stack → Pull and redeploy. Migrations run automatically when `web` starts.

### Check after deploy
- `https://mdcuconnect.docchula.com/admin/` shows the login page with styles
- Logs of `mdcuconnect_web` and `mdcuconnect_worker` in Portainer have no errors
- Create an admin user: Containers → `mdcuconnect_web` → Console → `python manage.py createsuperuser`
