import { useState } from 'react'
import { Routes, Route, useLocation } from 'react-router-dom'
import Sidebar from './components/Sidebar'
import DashboardHeader from './components/DashboardHeader'
import Home from './pages/Home'
import RiskPrediction from './pages/RiskPrediction'
import RiskMap from './pages/RiskMap'
import PreventionCenter from './pages/PreventionCenter'
import Alerts from './pages/Alerts'
import BlockchainRecords from './pages/BlockchainRecords'
import MonitoringControlCenter from './pages/MonitoringControlCenter'
import CitizenFireReport from './pages/CitizenFireReport'
import CitizenReports from './pages/CitizenReports'
import EmergencyIntelligence from './pages/EmergencyIntelligence'

export default function App() {
  const [isSidebarOpen, setIsSidebarOpen] = useState(false)
  const { pathname } = useLocation()

  // Public citizen reporting route — intentionally rendered WITHOUT the admin
  // sidebar/header. It is a standalone mobile-first page.
  if (pathname === '/report-fire') {
    return <CitizenFireReport />
  }

  return (
    <div className="flex min-h-screen bg-forest-bg text-forest-text font-body antialiased">
      {/* Sidebar Navigation */}
      <Sidebar isOpen={isSidebarOpen} onClose={() => setIsSidebarOpen(false)} />

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col min-w-0 overflow-x-hidden">
        <main className="flex-1 p-4 sm:p-6 lg:p-8 max-w-[1600px] w-full mx-auto">
          <DashboardHeader onMenuClick={() => setIsSidebarOpen(true)} />
          
          <div className="relative">
            <Routes>
              <Route path="/" element={<Home />} />
              <Route path="/prediction" element={<RiskPrediction />} />
              <Route path="/map" element={<RiskMap />} />
              <Route path="/prevention" element={<PreventionCenter />} />
              <Route path="/alerts" element={<Alerts />} />
              <Route path="/blockchain" element={<BlockchainRecords />} />
              <Route path="/monitoring" element={<MonitoringControlCenter />} />
              <Route path="/reports" element={<CitizenReports />} />
              <Route path="/intelligence" element={<EmergencyIntelligence />} />
            </Routes>
          </div>
        </main>
      </div>
    </div>
  )
}