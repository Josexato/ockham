-- Dónde guarda cada usuario sus capturas, y quién puede tocar qué.
--
-- Un solo depósito privado, «capturas». Dentro, cada usuario tiene una carpeta que se llama como su identificador:
--     capturas/<id del usuario>/<nombre del archivo>
-- Las reglas de abajo hacen que cada quien sólo pueda subir, ver y borrar lo que está en su propia carpeta.
-- Sin estas reglas Storage no deja subir nada a nadie.
--
-- Se puede correr más de una vez.

insert into storage.buckets (id, name, public)
values ('capturas', 'capturas', false)
on conflict (id) do nothing;

drop policy if exists "ockham: subir a la carpeta propia" on storage.objects;
create policy "ockham: subir a la carpeta propia" on storage.objects
    for insert to authenticated
    with check (bucket_id = 'capturas' and (storage.foldername(name))[1] = (select auth.uid())::text);

drop policy if exists "ockham: ver la carpeta propia" on storage.objects;
create policy "ockham: ver la carpeta propia" on storage.objects
    for select to authenticated
    using (bucket_id = 'capturas' and (storage.foldername(name))[1] = (select auth.uid())::text);

drop policy if exists "ockham: borrar de la carpeta propia" on storage.objects;
create policy "ockham: borrar de la carpeta propia" on storage.objects
    for delete to authenticated
    using (bucket_id = 'capturas' and (storage.foldername(name))[1] = (select auth.uid())::text);
