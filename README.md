# BlueLedger

BlueLedger is a StudentVUE grade dashboard with a hosted sign-in page and a local development option. Use Python 3.10 or newer.

## Course history and GPA

Open **GPA** for your district-reported GPAs and course weighting. Choose **Course history** there or open the **History** tab to see all courses. Search by course, school or code and filter by grade level. Each entry keeps its original term, school, mark and attempted and earned credits. A class can appear in more than one term.

When you sign in, BlueLedger reads the same district’s StudentVUE Course History page. The GPA values and dates come directly from the district. If StudentVUE provides GPA calculation rows, each GPA tab shows the included courses, credit weight and bonus as reported. Inclusion in a GPA does not necessarily earn extra points.

For Poudre, when the weighted calculation is missing, BlueLedger reads the **Unofficial High School Transcript** in memory. **Weighted courses** uses the transcript's AP, IB and PS (post-secondary) markers on completed courses. The app checks the transcript's grading scale, matches the courses to history by grade, term, title, mark and credits, and verifies that the result agrees with both reported GPAs at their displayed precision. This is a cross-check. The transcript lists program codes rather than itemized bonuses. Unsupported layouts, unmatched records or inconsistent totals leave weighting unavailable. BlueLedger discards the PDF and never estimates weighting from titles.

The web portal cookies and HTML are discarded after the read. BlueLedger keeps the selected course records and reported GPA data encrypted until sign-out or session expiry. Sign back in to refresh these records. Gradebook access also works if Course History is unavailable.

## Host on Vercel

The hosted entry point is `app.py`. Vercel detects the Flask app and installs `requirements.txt`. The older `server.py` is for local testing only.

1. Create an Upstash Redis database with its REST API enabled. Keep its REST token private.
2. Generate a session encryption key locally after installing the dependencies.

   ```powershell
   python -m pip install -r requirements.txt
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```

3. Import this project into Vercel using the Flask framework preset. Add these environment variables in the Vercel project settings.

   | Variable | Value |
   | --- | --- |
   | `APP_ORIGIN` | Your exact HTTPS deployment origin, such as `https://blueledger.example.com`, with no trailing path |
   | `STUDENTVUE_URL` | Your district's HTTPS portal origin, such as `https://district.edupoint.com` |
   | `BLUELEDGER_SESSION_KEY` | The generated Fernet key |
   | `UPSTASH_REDIS_REST_URL` | Your Upstash HTTPS REST URL |
   | `UPSTASH_REDIS_REST_TOKEN` | Your Upstash REST token |

4. Deploy and open the exact origin configured in `APP_ORIGIN`. If you use a custom domain, configure that domain first. Preview deployments need their own matching origin and should use separate session secrets and storage.
5. Sign in with your StudentVUE username and password. The default **Keep me signed in** setting uses a 30-day cookie. Sign out to revoke the session.

Do not add StudentVUE usernames or passwords to Vercel environment variables. The browser sends credentials to BlueLedger over HTTPS, and BlueLedger forwards them to the configured district. Passwords are not stored. The browser receives an opaque, Secure, HttpOnly, SameSite cookie. StudentVUE access and refresh tokens are encrypted in Redis. Sessions can end sooner if the district revokes or expires its tokens. Rotating the encryption key invalidates existing sessions.

The district is configured once per deployment. This uses an unofficial StudentVUE mobile API. SSO-only accounts or districts with mobile access disabled may not work. Review your district's rules and privacy requirements before hosting or sharing the app. Avoid committing `.env`, credentials, keys, or student data.

### Run the hosted version locally

Install the dependencies as above, set `STUDENTVUE_URL` in your environment or local `.env`, and run

```powershell
python app.py
```

Open [the local sign-in page](http://127.0.0.1:8767/login). Local development uses an in-memory session store and an ephemeral encryption key unless Redis and a key are configured. Sessions then end when the server restarts. Set `BLUELEDGER_WEB_PORT` to change the local port. If you also set `APP_ORIGIN`, it must match the local address.

Hosted grade snapshots are encrypted and scoped to the current session. Signing out removes them. The grade chart also estimates past changes from assignment dates when actual snapshots are unavailable.

Run the tests with `python -m unittest discover -v` and `node test_dashboard_math.js`. The hosted tests use fake district responses. A real district login and an actual Vercel deployment still need to be verified.

## Legacy local API

The original standard-library server can still be used for local testing without installing packages.

## Configure

Edit the local `.env` file. If it does not exist, copy `.env.example` to `.env`.

```dotenv
STUDENTVUE_URL=https://your-district.edupoint.com
STUDENTVUE_USERNAME=your_username
STUDENTVUE_PASSWORD=your_password
```

Use the HTTPS origin of your district's StudentVUE portal. For example, if your login page is `https://portal.example.org/PXP2_Login.aspx`, enter `https://portal.example.org`. You can quote values with single or double quotes if needed. Process environment variables override the file. The file is ignored by Git, but contains your password in plaintext, so keep it private. Do not paste credentials into chat.

## Run and test in PowerShell

Start the server in this folder.

```powershell
python server.py
```

Open [BlueLedger](http://127.0.0.1:8766/) in your browser. If needed, click **Log in to StudentVUE** to use your local `.env` credentials. Select a semester, quarter, and class to view grades, category weights, assignments, and what-if calculations. **Refresh** fetches the latest data.

The top navigation also opens the class schedule, attendance totals and events, school documents, available school messages, and student information. The target grade calculator estimates the score needed on a selected assignment. These workflows are inspired by [GradeCompass](https://gradecompass.org/), an independent project. BlueLedger is unaffiliated with GradeCompass and Edupoint.

The Mail view shows messages included in the district's school-message listing. Some districts do not expose message bodies or document downloads through the mobile API. Set `BLUELEDGER_PORT` to use another local port.

The grade history includes a dashed estimate reconstructed from current assignment scores and due dates. Actual observed grades are saved once per UTC day when you refresh, in `.data/grade-history.json`. This local file is ignored by Git. Historical grades from before the first refresh cannot be recovered from snapshots. The calculator and assignment weights are estimates and may differ from teacher rules such as dropped scores or rounding. Classes with different semester codes are linked by name when the match is unique.

The dashboard has no external JavaScript or CSS dependencies. Grade data and hypothetical assignments stay local. Hypotheticals are temporary and never submitted to StudentVUE.

In a second PowerShell window, log in using the values in `.env`. Changes to the file are read on each login.

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8766/login -ContentType 'application/json' -Body '{}'
Invoke-RestMethod -Uri http://127.0.0.1:8766/grades | ConvertTo-Json -Depth 100
```

Use `GET /grades?period=0` to fetch one reporting-period index. `GET /grades` requests each reporting period returned by the district and returns a `gradebooks` array. Course marks and assignments are kept in the district's response format. `GET /health` reports local server and session state. `POST /logout` with the same JSON body discards the in-memory session.

The server binds to the local machine only. Tokens stay in memory and are never returned by the API. Anyone with local access to the server can use the active session. Stop the server when finished.

## Compatibility

This uses the district's mobile JSON API, based on the community-maintained [StudentVUE API documentation](https://github.com/StudentVue/docs/blob/master/JSON-API.md). It is unofficial and district configurations vary. Google/SAML-only sign-in, disabled mobile access, and districts without the JSON API may not work. The login has to be tested with your own district and credentials. Check your district's acceptable-use rules before using it.

Run offline tests with `python -m unittest discover -v`.
