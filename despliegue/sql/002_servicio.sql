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
