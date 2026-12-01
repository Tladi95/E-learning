import { Navigate, Route, Routes } from 'react-router-dom'

function SetupPage() {
  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-50 px-6 text-slate-900">
      <section className="max-w-xl text-center">
        <h1 className="text-4xl font-semibold tracking-tight">Learning Platform</h1>
        <p className="mt-4 text-slate-600">The frontend project is ready.</p>
      </section>
    </main>
  )
}

function App() {
  return (
    <Routes>
      <Route path="/" element={<SetupPage />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

export default App
