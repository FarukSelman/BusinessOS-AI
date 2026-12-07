export type CustomerStatus = "ACTIVE" | "INACTIVE";

export interface Customer {
  id: string;
  business_id: string;
  name: string;
  email: string | null;
  phone: string | null;
  notes: string | null;
  status: CustomerStatus;
  created_at: string;
  updated_at: string;
  /** Liste uç noktası etiketleri de döner (müşteri başına ayrı istek gerekmez). */
  tags?: CustomerTagBrief[];
  /** Tamamlanan randevu sayısı (liste ve tek müşteri uç noktası döner). */
  completed_visits?: number;
  /** İptal edilmemiş, bugün ya da önceki son randevunun tarihi. */
  last_visit_date?: string | null;
  /** WhatsApp hatırlatmaları için açık onay (varsayılan kapalı). */
  whatsapp_opt_in?: boolean;
}

export interface WhatsAppConsent {
  opt_in: boolean;
  opt_in_at: string | null;
  /** STAFF | BOOKING_FORM */
  opt_in_source: string | null;
  opt_in_by_name: string | null;
  opt_out_at: string | null;
  opt_out_by_name: string | null;
}

export interface CustomerTagBrief {
  id: string;
  name: string;
  color: string;
}

export interface CustomerCreatePayload {
  name: string;
  email?: string | null;
  phone?: string | null;
  notes?: string | null;
}

export interface CustomerUpdatePayload {
  name?: string;
  email?: string | null;
  phone?: string | null;
  notes?: string | null;
  status?: CustomerStatus;
}
