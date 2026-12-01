# Learning Platform

The project is split into a Django API in `backend/` and a React app in
`frontend/`. API endpoints will be mounted under `/api/`; the Django admin
site is not registered in the URL configuration.

## Backend setup

1. Create a PostgreSQL database and copy `backend/.env.example` to
   `backend/.env`:

   ```powershell
   Copy-Item backend\.env.example backend\.env
   ```

   Replace the `SECRET_KEY` placeholder and set the database URL and the
   `SUPER_ADMIN_*` values.
2. From the repository root, create and activate a virtual environment, then
   install the backend dependencies:

   ```powershell
   py -m venv backend\.venv
   .\backend\.venv\Scripts\Activate.ps1
   pip install -r backend\requirements.txt
   ```

3. Apply the migrations and create the initial super admin:

   ```powershell
   cd backend
   python manage.py migrate
   python manage.py create_super_admin
   ```

   The command requires `SUPER_ADMIN_NAME`, `SUPER_ADMIN_EMAIL`, and
   `SUPER_ADMIN_PASSWORD` in `backend/.env`; it refuses to create a second
   super admin.
4. Start the API with `python manage.py runserver`. The development CORS
   origin defaults to `http://localhost:5173`.

## Frontend setup

```powershell
cd frontend
npm install
npm run dev
```

Run `npm run build` to type-check and create a production build.
