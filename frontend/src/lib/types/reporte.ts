export interface ResumenDiario {
    total_general: string;
    total_efectivo: string;
    total_tarjeta: string;
    total_pago_movil: string;
    cantidad_transacciones: number;
    cerrado: boolean;
    detalle: TransaccionDiaria[];
}

export interface TransaccionDiaria {
    hora: string;
    reserva_id: number;
    huesped: string;
    metodo_pago: string;
    numero_referencia: string;
    monto: string;
}

export interface IngresoPeriodo {
    fecha: string;
    total: string;
    efectivo: string;
    tarjeta: string;
    pago_movil: string;
}

export interface TotalesEstadoCuentaEmpresas {
    cantidad_reservas: number;
    monto_total_final: string;
    monto_pagado: string;
    saldo_pendiente: string;
}

export interface ReservaEstadoCuentaEmpresa {
    id: number;
    estado: string;
    modalidad_pago: string;
    fecha_entrada: string;
    fecha_salida: string;
    huesped: string;
    monto_total_final: string;
    monto_pagado: string;
    saldo_pendiente: string;
}

export interface GrupoEstadoCuentaEmpresa {
    id_empresa: number | null;
    nombre: string;
    rif: string;
    cantidad_reservas: number;
    monto_total_final: string;
    monto_pagado: string;
    saldo_pendiente: string;
    reservas: ReservaEstadoCuentaEmpresa[];
}

export interface EstadoCuentaEmpresas {
    totales: TotalesEstadoCuentaEmpresas;
    empresas: GrupoEstadoCuentaEmpresa[];
}