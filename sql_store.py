from datetime import date
import json
from threading import RLock
from collections import defaultdict
from werkzeug.security import generate_password_hash
from db import transaction, rows, scalar, DatabaseError
from store import Store


def password_hash(password):
    return generate_password_hash(password, method='pbkdf2:sha256:600000', salt_length=8)


def active(value):
    return str(value or '').strip().casefold() in ('activo', '1', 'true', 'si', 'sí', 'yes')


class SQLStore(Store):
    def __init__(self):
        self.lock = RLock()
        self.data = {}

    def load(self, c):
        data = {}
        data['donantes'] = rows(c, 'SELECT DonanteID id,RazonSocial nombre,Correo correo,TipoDeDonante tipo,COALESCE(Telefono,\'\') telefono FROM dbo.Donantes ORDER BY DonanteID')
        data['alimentos'] = rows(c, "SELECT AlimentoID id,NombreAlimento nombre,COALESCE(UnidadDeMedida,'') unidad,CategoriaAlimento categoria FROM dbo.Alimentos ORDER BY AlimentoID")
        data['organizaciones'] = rows(c, "SELECT OrganizacionID id,NombreOrganizacion nombre,COALESCE(Zona,'') zona,Direccion direccion,Contacto contacto,UsuarioID usuario_id FROM dbo.Organizaciones ORDER BY OrganizacionID")
        data['inventario'] = rows(c, "SELECT LoteID id,DonanteID donante,AlimentoID alimento,CONVERT(varchar(10),FechaIngreso,23) recepcion,CONVERT(varchar(10),FechaDeCaducidad,23) caducidad,CantidadDisponible existencia,CantidadInicio inicial,Vigencia vigencia FROM dbo.BA_LotesVigencia WHERE DonanteID IS NOT NULL AND AlimentoID IS NOT NULL AND FechaIngreso IS NOT NULL AND FechaDeCaducidad IS NOT NULL AND CantidadDisponible IS NOT NULL ORDER BY LoteID")
        data['solicitudes'] = rows(c, "SELECT SolicitudID id,folio,CONVERT(varchar(10),fecha_solicitud,23) fecha,estado,OrganizacionID organizacion FROM dbo.Solicitudes WHERE OrganizacionID IS NOT NULL ORDER BY SolicitudID")
        details = defaultdict(list)
        for row in rows(c, 'SELECT DetalleID id,SolicitudID solicitud,AlimentoID alimento,CantidadSolicitud cantidad FROM dbo.Detalle_Solicitud ORDER BY DetalleID'):
            details[row.pop('solicitud')].append(row)
        data['salidas'] = rows(c, "SELECT s.SalidaID id,s.LoteID lote,s.SolicitudID solicitud,s.DetalleID detalle,s.CantidadEntregada cantidad,CONVERT(varchar(19),s.fecha_salida,120) fecha FROM dbo.Salidas_Lote s JOIN dbo.Lotes l ON l.LoteID=s.LoteID JOIN dbo.Solicitudes r ON r.SolicitudID=s.SolicitudID WHERE l.DonanteID IS NOT NULL AND l.AlimentoID IS NOT NULL AND l.FechaIngreso IS NOT NULL AND l.FechaDeCaducidad IS NOT NULL AND l.CantidadDisponible IS NOT NULL AND r.OrganizacionID IS NOT NULL ORDER BY s.SalidaID")
        latest = {}
        for out in data['salidas']:
            if out['fecha']:
                latest[out['solicitud']] = max(latest.get(out['solicitud'], ''), out['fecha'][:10])
        for req in data['solicitudes']:
            req['detalles'] = details[req['id']]
            if (req['estado'] or '').casefold() in ('entregad@', 'entregada', 'entregado', 'surtida'):
                req['estado'] = 'Surtida'
                req['fecha_surtido'] = latest.get(req['id'], req['fecha'] or '')
        data['usuarios'] = rows(c, 'SELECT UsuarioID id,Nombre nombre,Correo usuario,[Contraseña] clave,Rol rol,Activo activo FROM dbo.Usuarios ORDER BY UsuarioID')
        for u in data['usuarios']:
            matches = [d['id'] for d in data['donantes'] if d['correo'].casefold() == u['usuario'].casefold()]
            u['donante'] = matches[0] if len(matches) == 1 and u['rol'].casefold() == 'donante' else None
            u['rol'] = {'admin':'Administrador','administrador':'Administrador','donante':'Donante','almacenista':'Almacenista','representante':'Representante'}.get(u['rol'].casefold(), u['rol'])
        audit = []
        for table, entity in [('AuditoriaLotes','Lotes'),('AuditoriaSolicitudes','Solicitudes'),('AuditoriaSalidasLotes','SalidasLote')]:
            audit += rows(c, f"SELECT '{entity}' entidad,a.AuditoriaID id,COALESCE(a.Operacion,'No registrado') operacion,COALESCE(u.Nombre,a.UsuarioSQL,'No registrado') usuario,CONVERT(varchar(19),a.FechaHora,120) fecha,a.ValoresAnteriores anterior,a.ValoresNuevos nuevo FROM dbo.{table} a LEFT JOIN dbo.Usuarios u ON u.UsuarioID=a.UsuarioID")
        data['auditoria'] = sorted(audit,key=lambda a:(a['fecha'] or '',a['id']))
        offers = rows(c, "SELECT OfertaID id,LoteID lote,DonanteID donante,AlimentoID alimento,NombrePropuesto nombre_propuesto,CategoriaPropuesta categoria_propuesta,UnidadPropuesta unidad_propuesta,Cantidad cantidad,CONVERT(varchar(10),Caducidad,23) caducidad,CONVERT(varchar(10),Fecha,23) fecha,Estado estado,COALESCE(Motivo,'') motivo FROM dbo.OfertasDonacion ORDER BY OfertaID")
        linked = {o['lote'] for o in offers if o['lote'] is not None}
        data['donaciones'] = [{'id':'L'+str(l['id']),'lote':l['id'],'donante':l['donante'],'alimento':l['alimento'],'cantidad':l['inicial'],'caducidad':l['caducidad'],'fecha':l['recepcion'],'estado':'Recibida','motivo':''} for l in data['inventario'] if l['id'] not in linked] + offers
        foods = {a['id']:a for a in data['alimentos']}
        for offer in data['donaciones']:
            food = foods.get(offer['alimento'])
            offer['alimento_nombre'] = food['nombre'] if food else offer.get('nombre_propuesto') or 'Sin catálogo'
            offer['unidad'] = food['unidad'] if food else offer.get('unidad_propuesta') or ''
        data['donaciones'].sort(key=lambda o:(o['fecha'],str(o['id'])))
        data['errores'] = rows(c, "SELECT e.ErrorID id,e.MensajeError mensaje,e.Procedimiento procedimiento,e.NumeroError numero,e.LineaError linea,COALESCE(u.Nombre,e.UsuarioSQL,'No registrado') usuario,CONVERT(varchar(19),e.FechaHora,120) fecha FROM dbo.RegistrarErrores e LEFT JOIN dbo.Usuarios u ON u.UsuarioID=e.UsuarioID ORDER BY e.ErrorID")
        return data

    def refresh(self):
        with transaction() as c:
            self.data = self.load(c)

    def actor_id(self, username):
        return next((u['id'] for u in self.data['usuarios'] if u['usuario'] == username), None)

    def create_admin(self, password):
        if not password or len(password)>128:
            raise ValueError('Contraseña inválida.')
        with transaction() as c:
            if scalar(c, 'SELECT COUNT(*) FROM dbo.Usuarios WITH (UPDLOCK,HOLDLOCK) WHERE LOWER(Correo)=?', 'admin'):
                raise ValueError('Ya existe una cuenta admin. No se cambió su contraseña.')
            c.execute('INSERT dbo.Usuarios(Nombre,Correo,[Contraseña],Rol,Activo) VALUES (?,?,?,?,?)','admin','admin',password_hash(password),'Administrador','Activo')

    def register_donor(self, values, password):
        with transaction('Publico',autocommit=True) as c:
            return scalar(c,'EXEC dbo.BA_RegistrarDonanteCuenta ?,?,?,?,?,?',values['nombre'],values['correo'],password_hash(password),values['fiscal'],values['tipo'],values['telefono'])

    def save_catalog(self, table, values, id=None, user=None):
        with transaction('Administrador',user['id']) as c:
            if table == 'donantes':
                if scalar(c,'SELECT COUNT(DonanteID) FROM dbo.Donantes WITH (UPDLOCK,HOLDLOCK) WHERE LOWER(Correo)=? AND DonanteID<>?',values['correo'].lower(),id or 0):
                    raise ValueError('El correo ya pertenece a otro donante.')
                if id:
                    old = self.require(table,id)
                    if old['correo'].casefold()!=values['correo'].casefold() and scalar(c,'SELECT COUNT(*) FROM dbo.Usuarios WHERE LOWER(Correo) IN (?,?)',old['correo'].lower(),values['correo'].lower()):
                        raise ValueError('No se puede cambiar el correo de un donante con cuenta vinculada.')
                    c.execute('UPDATE dbo.Donantes SET RazonSocial=?,Correo=?,TipoDeDonante=?,Telefono=? WHERE DonanteID=?',values['nombre'],values['correo'],values['tipo'],values['telefono'],id)
                else:
                    if scalar(c,'SELECT COUNT(*) FROM dbo.Usuarios WHERE LOWER(Correo)=?',values['correo'].lower()):
                        raise ValueError('Este correo ya está asociado a un usuario.')
                    c.execute('EXEC dbo.RegistroDonante ?,?,?,?,?',values['nombre'],values['fiscal'],values['tipo'],values['correo'],values['telefono'])
            elif table == 'alimentos':
                if id:
                    c.execute('UPDATE dbo.Alimentos SET NombreAlimento=?,CategoriaAlimento=?,UnidadDeMedida=? WHERE AlimentoID=?',values['nombre'],values['categoria'],values['unidad'],id)
                else:
                    c.execute('INSERT dbo.Alimentos(NombreAlimento,CategoriaAlimento,UnidadDeMedida) VALUES (?,?,?)',values['nombre'],values['categoria'],values['unidad'])
            elif table == 'organizaciones':
                if id:
                    c.execute('UPDATE dbo.Organizaciones SET NombreOrganizacion=?,Zona=?,Direccion=?,Contacto=? WHERE OrganizacionID=?',values['nombre'],values['zona'],values['direccion'],values['contacto'],id)
                else:
                    c.execute('EXEC dbo.RegistrarOrganizacion ?,?,?,?,?,?',values['nombre'],values['documento'],values['direccion'],values['contacto'],values['zona'],None)

    def receive_lot(self,v,user):
        with transaction(user['rol'],user['id']) as c:
            return scalar(c,'EXEC dbo.BA_RecibirLote ?,?,?,?,?',v['donante'],v['alimento'],v['existencia'],v['recepcion'],v['caducidad'])

    def create_request(self,organization,details,user):
        with transaction(user['rol'],user['id'],autocommit=True) as c:
            return scalar(c,'EXEC dbo.BA_RegistrarSolicitudCompleta ?,?',organization,json.dumps(details,ensure_ascii=False))

    def add_offer(self,v,user):
        with transaction('Donante',user['id']) as c:
            c.execute('EXEC dbo.BA_CrearOferta ?,?,?,?,?,?',v.get('alimento'),v.get('nombre'),v.get('categoria'),v.get('unidad'),v['cantidad'],v['caducidad'])

    def receive_donation(self,id,user):
        with transaction(user['rol'],user['id'],autocommit=True) as c:
            c.execute('EXEC dbo.BA_ProcesarOferta ?,?,?',id,1,None)
            while c.nextset(): pass

    def reject_donation(self,id,user,reason):
        with transaction(user['rol'],user['id'],autocommit=True) as c:
            c.execute('EXEC dbo.BA_ProcesarOferta ?,?,?',id,0,reason)
            while c.nextset(): pass

    def supply(self,id,user):
        with transaction(user['rol'],user['id'],autocommit=True) as c:
            c.execute('EXEC dbo.BA_SurtirSolicitud ?',id)
            while c.nextset(): pass

    def report(self,year,user):
        with transaction('Administrador',user['id']) as c:
            pivot=rows(c,'EXEC dbo.BA_ReporteZonaMes ?',year)
            ranking=rows(c,'SELECT OrganizacionID,NombreOrganizacion,Total,Posicion FROM dbo.BA_ClasificacionOrganizaciones ORDER BY Posicion,OrganizacionID')
            return pivot,ranking

    def origin(self,folio,user):
        with transaction(user['rol'],user['id']) as c:
            result=rows(c,'EXEC dbo.BA_OrigenSalida ?',folio or None)
        return [(r['folio'],r['NombreOrganizacion'],r['NombreAlimento'],r['LoteID'],r['RazonSocial'],r['CantidadEntregada'],str(r['FechaIngreso'])[:10],str(r['FechaDeCaducidad'])[:10],str(r['fecha_salida'])[:19],r['DetalleID']) for r in result]

    def donor_outputs(self,user):
        with transaction('Donante',user['id']) as c:
            result=rows(c,'EXEC dbo.BA_OrigenSalida NULL')
        return [{'folio':r['folio'],'lote':r['LoteID'],'alimento':r['NombreAlimento'],'unidad':r['UnidadDeMedida'],'cantidad':r['CantidadEntregada'],'organizacion':r['NombreOrganizacion'],'organizacion_id':r['OrganizacionID'],'fecha':str(r['fecha_salida'])[:19]} for r in result]

    def scope(self,user):
        with transaction('Representante',user['id']) as c:
            orgs={r['OrganizacionID'] for r in rows(c,'SELECT OrganizacionID FROM dbo.BA_OrganizacionesPropias')}
            reqs={r['SolicitudID'] for r in rows(c,'SELECT SolicitudID FROM dbo.BA_SolicitudesPropias')}
        return orgs,reqs

    def own_offers(self,user):
        with transaction('Donante',user['id']) as c:
            ids={r['OfertaID'] for r in rows(c,'SELECT OfertaID FROM dbo.BA_OfertasPropias')}
        return [o for o in self.data['donaciones'] if o['donante']==user['donante'] and (isinstance(o['id'],str) or o['id'] in ids)]

    def confidential(self,table,id,user):
        with transaction('Administrador',user['id']) as c:
            return scalar(c,'EXEC dbo.BA_DescifrarDatos ?,?',table,id)

    def manage_user(self,values,user):
        with transaction('Administrador',user['id']) as c:
            action=values['accion']
            if action=='crear':
                if scalar(c,'SELECT COUNT(*) FROM dbo.Usuarios WITH (UPDLOCK,HOLDLOCK) WHERE Correo=?',values['usuario']):
                    raise ValueError('El usuario ya existe.')
                target=scalar(c,'INSERT dbo.Usuarios(Nombre,Correo,[Contraseña],Rol,Activo) VALUES (?,?,?,?,?); SELECT CONVERT(int,SCOPE_IDENTITY())',values['nombre'],values['usuario'],password_hash(values['clave']),values['rol'],'Activo')
            else:
                target=values['id']
                old=self.require('usuarios',target)
                if target==user['id']:
                    raise ValueError('No puedes cambiar tu propia cuenta.')
                if action=='estado':
                    c.execute('UPDATE dbo.Usuarios SET Activo=? WHERE UsuarioID=?','Inactivo' if active(old['activo']) else 'Activo',target)
                    return
                if old['rol']=='Donante':
                    raise ValueError('El rol del donante registrado no se cambia.')
                c.execute('UPDATE dbo.Usuarios SET Rol=? WHERE UsuarioID=?',values['rol'],target)
            if values['rol']=='Representante':
                org=values['organizacion']
                if not org:
                    raise ValueError('Selecciona la organización del representante.')
                assigned=scalar(c,'SELECT UsuarioID FROM dbo.Organizaciones WITH (UPDLOCK,HOLDLOCK) WHERE OrganizacionID=?',org)
                if assigned not in (None,target):
                    raise ValueError('La organización ya tiene representante.')
                c.execute('UPDATE dbo.Organizaciones SET UsuarioID=NULL WHERE UsuarioID=?',target)
                c.execute('UPDATE dbo.Organizaciones SET UsuarioID=? WHERE OrganizacionID=?',target,org)
            else:
                c.execute('UPDATE dbo.Organizaciones SET UsuarioID=NULL WHERE UsuarioID=?',target)
