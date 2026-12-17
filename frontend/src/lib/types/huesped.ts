import type { Ocupacion } from './configuracion';

export interface Huesped {
    id: number;
    tipo_documento: 'V' | 'E' | 'J' | 'P';
    numero_documento: string;
    nombres: string;
    apellidos: string;
    fecha_nacimiento: string;
    edad: number;
    nacionalidad: string;
    estado_civil: string;
    telefono: string;
    email: string;
    direccion: string;
    ocupacion: number | null;
    ocupacion_detalle: Ocupacion | null;
    alergias: string;
    medio_transporte: string | null;
    categoria: 'VIP' | 'Estándar';
    credito_autorizado: boolean;
    limite_credito: number | null;
    observaciones: string;
}

export interface HuespedCreate {
    tipo_documento: string;
    numero_documento: string;
    nombres: string;
    apellidos: string;
    fecha_nacimiento: string;
    edad?: number;
    nacionalidad: string;
    estado_civil: string;
    telefono: string;
    email: string;
    direccion?: string;
    ocupacion?: number | null;
    alergias?: string;
    medio_transporte?: string | null;
    categoria: string;
    credito_autorizado: boolean;
    limite_credito?: number | null;
    observaciones?: string;
}
