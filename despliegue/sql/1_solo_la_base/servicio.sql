-- Los datos del servicio Ockham: perfiles, trabajos y auditoría.
--
-- Viven en su propio esquema, «ockham», y el servicio entra con un usuario propio que sólo puede tocar ese esquema.
-- Ninguna tabla de aquí apunta con una clave foránea a las de Auth o Storage: se relacionan por el identificador
-- del usuario, para que cada almacén pueda mudarse o cambiar sin arrastrar al otro.
--
-- Se puede correr más de una vez. La contraseña del usuario llega como variable de psql (-v clave=...).

create schema if not exists ockham;

do $$
begin
    if not exists (select from pg_roles where rolname = 'ockham_servicio') then
        create role ockham_servicio login;
    end if;
end
$$;
alter role ockham_servicio password :'clave';

-- Quién es cada usuario para Ockham y qué puede hacer.
create table if not exists ockham.perfiles (
    usuario       uuid primary key,
    rol           text not null default 'usuario' check (rol in ('usuario', 'administrador')),
    -- Recetas habilitadas a este usuario, además de las que cualquiera puede usar.
    recetas       text[] not null default '{}',
    -- Cuántos trabajos puede pedir por día.
    trabajos_dia  integer not null default 50 check (trabajos_dia >= 0),
    creado        timestamptz not null default now()
);

create table if not exists ockham.trabajos (
    -- El identificador lo pone la app: repetir el mismo pedido no crea otro trabajo.
    id             uuid primary key,
    usuario        uuid not null,
    receta         text not null,
    parametros     jsonb not null,
    entradas       jsonb not null,
    -- Resumen del pedido, para distinguir «el mismo pedido otra vez» de «otro pedido con el mismo identificador».
    huella         text not null,
    estado         text not null check (estado in ('queued', 'submitting', 'starting', 'running', 'collecting',
                                                   'cancelling', 'succeeded', 'failed', 'cancelled', 'timed_out')),
    -- Por qué falló, en palabras que la app puede mostrar.
    motivo         text,
    resultado      jsonb,
    -- El identificador del trabajo en la plataforma de IA, cuando la hay.
    id_plataforma  text,
    creado         timestamptz not null default now(),
    actualizado    timestamptz not null default now(),
    empezado       timestamptz,
    terminado      timestamptz
);
create index if not exists trabajos_en_cola on ockham.trabajos (creado) where estado = 'queued';
create index if not exists trabajos_por_usuario on ockham.trabajos (usuario, creado desc);

-- Registro de todo lo que hizo el servicio. Sólo crece.
create table if not exists ockham.auditoria (
    n        bigint generated always as identity primary key,
    cuando   timestamptz not null default now(),
    usuario  uuid,
    accion   text not null,
    trabajo  uuid,
    datos    jsonb not null default '{}'
);

grant usage on schema ockham to ockham_servicio;
grant select, insert, update on ockham.perfiles, ockham.trabajos to ockham_servicio;
-- A la auditoría el servicio sólo le puede agregar y leer: ni cambiar ni borrar una línea.
revoke all on ockham.auditoria from ockham_servicio;
grant select, insert on ockham.auditoria to ockham_servicio;

-- ------------------------------------------------------------------ trabajos en plataformas de IA
-- Se agregan con «if not exists» para que una instalación anterior se ponga al día al volver a instalar.

-- Segundos de GPU que usó el trabajo, según la plataforma. Es lo que se descuenta del presupuesto.
alter table ockham.trabajos add column if not exists segundos_gpu numeric not null default 0;
-- Huella del secreto de los enlaces de este trabajo: con él, la máquina que lo procesa baja las entradas y sube
-- las salidas. Sólo se guarda la huella, y sólo vale mientras el trabajo está corriendo.
alter table ockham.trabajos add column if not exists enlace text;
-- Lo que el trabajo subió por esos enlaces: nombre, ruta, tamaño y huella de cada archivo.
alter table ockham.trabajos add column if not exists salidas jsonb not null default '[]';
create unique index if not exists trabajos_por_enlace on ockham.trabajos (enlace) where enlace is not null;

-- Presupuesto: cuántos segundos de GPU puede gastar cada usuario por día.
alter table ockham.perfiles add column if not exists segundos_gpu_dia integer not null default 1800
    check (segundos_gpu_dia >= 0);
