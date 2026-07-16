import React from 'react'
import ReactDOM from 'react-dom/client'
import { createBrowserRouter, RouterProvider } from 'react-router-dom'
import App from './App'
import ProjectsPage from './pages/ProjectsPage'
import ProjectDetailPage from './pages/ProjectDetailPage'
import InterviewSetupPage from './pages/InterviewSetupPage'
import LivePage from './pages/LivePage'
import SummaryPage from './pages/SummaryPage'
import JoinPage from './pages/JoinPage'
import './styles.css'

const router = createBrowserRouter([
  { path: '/join/:iid', element: <JoinPage /> },
  {
    path: '/',
    element: <App />,
    children: [
      { index: true, element: <ProjectsPage /> },
      { path: 'projects/:pid', element: <ProjectDetailPage /> },
      { path: 'interviews/:iid/setup', element: <InterviewSetupPage /> },
      { path: 'interviews/:iid/live', element: <LivePage /> },
      { path: 'interviews/:iid/summary', element: <SummaryPage /> },
    ],
  },
])

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <RouterProvider router={router} />
  </React.StrictMode>,
)
