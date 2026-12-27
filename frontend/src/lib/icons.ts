import {
  ArrowLeftRight, BarChart3, BookOpen, Building2, ClipboardCheck, FileText, LayoutDashboard, Mail, ScrollText,
  Settings, Sparkles, Table2, Ticket, TriangleAlert, Upload, Users, type LucideIcon,
} from 'lucide-react'

export const ICONS: Record<string, LucideIcon> = {
  '/': LayoutDashboard, '/upload': Upload, '/documents': FileText, '/reconciliation': ArrowLeftRight, '/passports': FileText,
  '/trades': Table2, '/exceptions': TriangleAlert, '/ai': Sparkles, '/tickets': Ticket, '/emails': Mail,
  '/approvals': ClipboardCheck, '/knowledge': BookOpen, '/reports': BarChart3, '/audit': ScrollText, '/brokers': Building2,
  '/users': Users, '/settings': Settings,
}
