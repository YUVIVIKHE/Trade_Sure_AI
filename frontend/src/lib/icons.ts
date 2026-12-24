import {
  ArrowLeftRight, BarChart3, Building2, ClipboardCheck, FileText, LayoutDashboard, Mail, ScrollText,
  Settings, Sparkles, Table2, Ticket, TriangleAlert, Upload, Users, type LucideIcon,
} from 'lucide-react'

export const ICONS: Record<string, LucideIcon> = {
  '/': LayoutDashboard, '/upload': Upload, '/documents': FileText, '/reconciliation': ArrowLeftRight,
  '/trades': Table2, '/exceptions': TriangleAlert, '/ai': Sparkles, '/tickets': Ticket, '/emails': Mail,
  '/approvals': ClipboardCheck, '/reports': BarChart3, '/audit': ScrollText, '/brokers': Building2,
  '/users': Users, '/settings': Settings,
}
