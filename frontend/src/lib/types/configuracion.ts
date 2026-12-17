export interface ConfiguracionGeneral {
    nombre_hotel?: string;
    rif?: string;
    direccion?: string;
    telefono?: string;
    telefono_2?: string;
    email?: string;
    logo?: string;
}

export interface Ocupacion {
    id: number;
    nombre: string;
    color: string;
}
