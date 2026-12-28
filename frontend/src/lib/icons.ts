import {
  Activity, ArrowLeftRight, BarChart3, BookOpen, Building2, ClipboardCheck, FileText, Landmark, Layers, LayoutDashboard, Mail, MailOpen, ScrollText,
  Settings, ShieldAlert, Sparkles, Table2, Ticket, TrendingUp, TriangleAlert, Upload, Users, type LucideIcon,
} from 'lucide-react'

export const ICONS: Record<string, LucideIcon> = {
  '/': LayoutDashboard, '/activity': Activity, '/upload': Upload, '/bulk-jobs': Layers, '/documents': FileText,
  '/reconciliation': ArrowLeftRight, '/settlement': Landmark, '/risk': ShieldAlert, '/intelligence': TrendingUp,
  '/passports': FileText, '/trades': Table2, '/exceptions': TriangleAlert, '/ai': Sparkles, '/tickets': Ticket,
  '/emails': Mail, '/broker-comms': MailOpen, '/approvals': ClipboardCheck, '/knowledge': BookOpen,
  '/reports': BarChart3, '/audit': ScrollText, '/brokers': Building2, '/users': Users, '/settings': Settings,
}
