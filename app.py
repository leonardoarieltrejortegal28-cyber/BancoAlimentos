from datetime import date, timedelta
from collections import Counter
import os
import secrets
from flask import Flask, render_template, request, session, redirect, url_for, flash, abort
from werkzeug.security import generate_password_hash, check_password_hash
from sql_store import SQLStore, active
from db import DatabaseError, migrate, install
from business_rules import validate_food_dates_and_quantity
import sys
from getpass import getpass

ROLES = ('Administrador','Almacenista','Representante','Donante')
ADMIN=('Administrador',)
WAREHOUSE=('Administrador','Almacenista')
REQUESTERS=('Administrador','Representante')
INTERNAL=('Administrador','Almacenista','Representante')
PAGES={
'inicio':('Panel principal',INTERNAL),'donaciones':('Donaciones',WAREHOUSE),'donantes':('Donantes',ADMIN),'alimentos':('Alimentos',ADMIN),'organizaciones':('Organizaciones',ADMIN),'recepcion':('Recepción de lotes',WAREHOUSE),'inventario':('Inventario por lote',WAREHOUSE),'solicitudes':('Solicitudes',INTERNAL),'surtido':('Surtido FEFO',WAREHOUSE),'trazabilidad':('Trazabilidad',INTERNAL),'reportes':('PIVOT',ADMIN),'auditoria':('Auditoría',ADMIN),'usuarios':('Usuarios y permisos',ADMIN)}
CATALOGS = {'donantes': [('nombre', 'Razón social'), ('correo', 'Correo'), ('tipo','Tipo de donante'), ('telefono','Teléfono')], 'alimentos': [('nombre', 'Nombre'), ('unidad', 'Unidad'), ('categoria','Categoría')], 'organizaciones': [('nombre', 'Nombre'), ('zona', 'Zona'), ('direccion','Dirección'), ('contacto','Contacto')]}

def create_app():
    app = Flask(__name__)
    app.config.update(SECRET_KEY=os.environ.get('SECRET_KEY') or secrets.token_hex(32), SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax')
    store = SQLStore()
    app.extensions['store'] = store

    def csrf():
        if 'csrf' not in session:
            session['csrf'] = secrets.token_hex(24)
        return session['csrf']

    app.jinja_env.globals.update(csrf=csrf)

    @app.before_request
    def protect():
        if request.method == 'POST' and not secrets.compare_digest(request.form.get('csrf', ''), session.get('csrf', '-') ):
            abort(400)
        if request.endpoint not in ('static', 'logout'):
            store.lock.acquire()
            from flask import g
            g.store_locked = True
            store.refresh()

    @app.teardown_request
    def release(error):
        from flask import g
        if getattr(g, 'store_locked', False):
            g.store_locked = False
            store.lock.release()

    def current():
        user = store.get('usuarios', session.get('user_id'))
        return user if user and active(user['activo']) and user['rol'] in ROLES and (user['rol'] != 'Donante' or user['donante']) else None

    def text(key, limit=120):
        value = request.form.get(key, '').strip()
        if not value or len(value) > limit:
            raise ValueError('Revisa los campos obligatorios y su longitud.')
        return value

    def integer(key):
        raw = request.form.get(key, '0').strip()
        try:
            value = int(raw)
        except (TypeError, ValueError):
            raise ValueError('La cantidad y los identificadores deben ser números enteros.')
        if value <= 0 or value > 2147483647:
            raise ValueError('Ingresa un número entero positivo válido.')
        return value

    def name(table, id):
        record = store.get(table, id)
        return record['nombre'] if record else '—'

    @app.route('/login', methods=['GET', 'POST'])
    def login():
        if request.method == 'POST':
            with store.lock:
                matches = [u for u in store.data['usuarios'] if u['usuario'].casefold() == request.form.get('usuario', '').strip().casefold()]
                user = matches[0] if len(matches) == 1 else None
                if user and active(user['activo']) and user['rol'] in ROLES and (user['rol'] != 'Donante' or user['donante']) and user['clave'].startswith('pbkdf2:') and check_password_hash(user['clave'], request.form.get('clave', '')):
                    session.clear()
                    session['user_id'] = user['id']
                    return redirect(url_for('donor_portal') if user['rol'] == 'Donante' else url_for('page', section='inicio'))
            flash('Usuario o contraseña incorrectos.', 'error')
        return render_template('login.html')

    @app.post('/logout')
    def logout():
        session.clear()
        return redirect(url_for('home'))

    @app.get('/')
    def home():
        user = current()
        return render_template('home.html', user=user)

    @app.route('/registro', methods=['GET', 'POST'])
    def register():
        if current():
            return redirect(url_for('home'))
        if request.method == 'POST':
            with store.lock:
                try:
                    password = text('clave', 128)
                    full_name, email = text('nombre', 100), text('correo', 100)
                    if len(password) < 8:
                        raise ValueError('La contraseña debe tener al menos 8 caracteres.')
                    if '@' not in email or '.' not in email.split('@')[-1]:
                        raise ValueError('Ingresa un correo válido.')
                    values = {'nombre': full_name, 'correo': email, 'fiscal': text('fiscal',50), 'tipo': text('tipo',50), 'telefono': text('telefono',100)}
                    user_id = store.register_donor(values,password)
                    session.clear()
                    session['user_id'] = user_id
                    flash('Tu cuenta está lista. Ya puedes ofrecer alimentos.', 'success')
                    return redirect(url_for('donor_portal'))
                except ValueError as error:
                    flash(str(error), 'error')
        return render_template('register.html')

    @app.route('/donante', methods=['GET', 'POST'])
    def donor_portal():
        with store.lock:
            user = current()
            if not user:
                return redirect(url_for('login'))
            if user['rol'] != 'Donante':
                abort(403)
            donor = store.require('donantes', user['donante'])
            if request.method == 'POST':
                try:
                    quantity = integer('cantidad')
                    proposed = request.form.get('alimento') == 'otro'
                    food = None if proposed else integer('alimento')
                    if proposed:
                        extra = {'nombre':text('nombre_propuesto',100),'categoria':text('categoria_propuesta',50),'unidad':text('unidad_propuesta',30)}
                        category, unit = extra['categoria'], extra['unidad']
                    else:
                        selected_food = store.require('alimentos', food)
                        extra = {}
                        category, unit = selected_food['categoria'], selected_food['unidad']
                    expiration = date.fromisoformat(text('caducidad'))
                    validate_food_dates_and_quantity(quantity, category, unit, expiration)
                    store.add_offer({'alimento':food,'cantidad':quantity,'caducidad':expiration.isoformat(),**extra},user)
                    flash('Donación enviada. El inventario se actualizará cuando el administrador confirme la recepción física.', 'success')
                except ValueError as error:
                    flash(str(error), 'error')
                return redirect(url_for('donor_portal'))
            own = store.own_offers(user)
            outputs=store.donor_outputs(user)
            organizations={r['organizacion_id'] for r in outputs}
            return render_template('donor.html', user=user, donor=donor, donations=own, foods=store.data['alimentos'], outputs=outputs, org_count=len(organizations), today=date.today().isoformat(), name=name)

    @app.route('/panel/<section>', methods=['GET', 'POST'])
    def page(section):
        with store.lock:
            user = current()
            if not user:
                return redirect(url_for('login'))
            if section not in PAGES:
                abort(404)
            if user['rol'] not in PAGES[section][1]:
                abort(403)
            data = store.data
            if user['rol']=='Representante':
                org_ids,req_ids=store.scope(user)
                data={**data,'organizaciones':[o for o in data['organizaciones'] if o['id'] in org_ids],'solicitudes':[r for r in data['solicitudes'] if r['id'] in req_ids],'inventario':[],'donaciones':[],'auditoria':[],'errores':[],'usuarios':[],'donantes':[],'salidas':[]}
            if request.method == 'POST':
                try:
                    if section in CATALOGS:
                        limits = {'nombre':100,'correo':100,'unidad':30,'zona':50,'tipo':50,'telefono':100,'categoria':50,'direccion':100,'contacto':100}
                        values = {key: text(key,limits[key]) for key,_ in CATALOGS[section]}
                        if section == 'donantes' and ('@' not in values['correo'] or '.' not in values['correo'].split('@')[-1]):
                            raise ValueError('Ingresa un correo válido.')
                        id = request.form.get('id','')
                        if id:
                            store.require(section,int(id))
                        elif section == 'donantes':
                            values['fiscal'] = text('fiscal',50)
                        elif section == 'organizaciones':
                            values['documento'] = text('documento',100)
                        store.save_catalog(section,values,int(id) if id else None,user)
                    elif section == 'recepcion':
                        donor, food, quantity = integer('donante'), integer('alimento'), integer('cantidad')
                        store.require('donantes', donor)
                        food_record = store.require('alimentos', food)
                        received, expiration = date.fromisoformat(text('recepcion')), date.fromisoformat(text('caducidad'))
                        if received > date.today() or expiration < date.today():
                            raise ValueError('La recepción no puede ser futura y no se aceptan lotes ya caducados.')
                        validate_food_dates_and_quantity(quantity, food_record['categoria'], food_record['unidad'], expiration, received)
                        store.receive_lot({'donante': donor, 'alimento': food, 'recepcion': received.isoformat(), 'caducidad': expiration.isoformat(), 'existencia': quantity},user)
                    elif section == 'solicitudes':
                        if user['rol'] not in REQUESTERS: abort(403)
                        foods, quantities = request.form.getlist('alimento'), request.form.getlist('cantidad')
                        if not foods or len(foods) != len(quantities) or len(foods) > 100:
                            raise ValueError('Agrega al menos un alimento válido.')
                        organization = integer('organizacion')
                        if not any(o['id']==organization for o in data['organizaciones']): abort(403)
                        details = []
                        for index, (food, quantity) in enumerate(zip(foods, quantities), 1):
                            food, quantity = int(food), int(quantity)
                            store.require('alimentos', food)
                            if not 0 < quantity <= 2147483647:
                                raise ValueError('Las cantidades deben ser enteras positivas.')
                            details.append({'id': index, 'alimento': food, 'cantidad': quantity})
                        store.create_request(organization,details,user)
                    elif section == 'surtido':
                        store.supply(integer('id'), user)
                    elif section == 'donaciones':
                        action = request.form.get('accion')
                        if action == 'recibir':
                            store.receive_donation(integer('id'), user)
                        elif action == 'rechazar':
                            store.reject_donation(integer('id'), user, text('motivo', 200))
                        else:
                            raise ValueError('Acción no válida.')
                    elif section == 'usuarios':
                        action=request.form.get('accion')
                        if action not in ('crear','rol','estado'): raise ValueError('Acción inválida.')
                        values={'accion':action}
                        if action!='crear': values['id']=integer('id')
                        if action!='estado':
                            values['rol']=text('rol',50)
                            if values['rol'] not in INTERNAL: raise ValueError('Rol inválido.')
                            values['organizacion']=integer('organizacion') if request.form.get('organizacion') else None
                            if values['organizacion']: store.require('organizaciones',values['organizacion'])
                        if action=='crear':
                            values.update(nombre=text('nombre',100),usuario=text('usuario',100),clave=text('clave',128))
                            if len(values['clave'])<8: raise ValueError('Usa al menos ocho caracteres.')
                        store.manage_user(values,user)
                    else:
                        abort(403)
                    flash('Operación realizada correctamente.', 'success')
                except ValueError as error:
                    flash(str(error), 'error')
                return redirect(url_for('page', section=section))
            today = date.today().isoformat()
            requests = data['solicitudes']
            valid = [l for l in data['inventario'] if l['existencia'] > 0 and l['recepcion'] <= today <= l['caducidad']]
            totals = Counter()
            for lot in valid:
                totals[name('alimentos', lot['alimento']) + ' (' + store.require('alimentos', lot['alimento'])['unidad'] + ')'] += lot['existencia']
            metrics = [('Solicitudes pendientes', sum(r['estado'] == 'Pendiente' for r in requests)), ('Solicitudes surtidas', sum(r['estado'] == 'Surtida' for r in requests))]
            metrics = [('Lotes vigentes', len(valid)), ('Alimentos disponibles', len(totals))] + metrics
            def status(lot):
                return lot['vigencia']
            folio = request.args.get('folio', '').strip()
            outputs = store.origin(folio,user) if section=='trazabilidad' else []
            reports = Counter((store.require('organizaciones', r['organizacion'])['zona'], r.get('fecha_surtido','')[:7]) for r in data['solicitudes'] if r['estado'] == 'Surtida')
            year=request.args.get('anio',date.today().year,type=int)
            if not 1900<=year<=9999: year=date.today().year
            pivot,ranking=store.report(year,user) if section=='reportes' else ([],[])
            if user['rol']=='Representante': metrics=metrics[2:]
            plans = {}
            if section == 'surtido':
                for req in requests:
                    if req['estado'] != 'Pendiente':
                        continue
                    try:
                        plans[req['id']] = {'rows': store.plan_supply(req['id']), 'error': None}
                    except ValueError as error:
                        plans[req['id']] = {'rows': [], 'error': str(error)}
            alerts = [l for l in valid if status(l) == 'Próximo a caducar']
            activity = list(reversed(data['auditoria'][-5:])) if user['rol'] == 'Administrador' else []
            counts = Counter(r['estado'] for r in requests)
            days = [(date.today() - timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
            trend = [(day, sum(r.get('fecha_surtido') == day for r in requests)) for day in days]
            edit = store.get(section, request.args.get('editar', type=int)) if section in CATALOGS else None
            return render_template('panel.html', pivot=pivot,ranking=ranking,year=year, pending_donations=sum(d['estado'] == 'Pendiente' for d in data['donaciones']), section=section, title=PAGES[section][0], pages=PAGES, roles=ROLES, user=user, data=data, catalogs=CATALOGS, edit=edit, name=name, requests=requests, metrics=metrics, totals=totals, today=today, status=status, outputs=outputs, reports=reports, folio=folio, plans=plans, alerts=alerts, activity=activity, counts=counts, trend=trend)

    @app.post('/confidencial/<table>/<int:id>')
    def confidential(table,id):
        user=current()
        if not user: return redirect(url_for('login'))
        if user['rol']!='Administrador' or table not in ('donantes','organizaciones'): abort(403)
        record=store.require(table,id)
        value=store.confidential(table,id,user)
        response=app.make_response(render_template('confidential.html',record=record,table=table,value=value,user=user))
        response.headers['Cache-Control']='no-store'
        return response

    @app.after_request
    def privacy(response):
        if request.endpoint!='static': response.headers['Cache-Control']='no-store'
        return response

    @app.errorhandler(DatabaseError)
    def database_error(error):
        return render_template('db_error.html',message=str(error)),503

    @app.errorhandler(403)
    def forbidden(error):
        return render_template('error.html'), 403

    return app

app = create_app()

if __name__ == '__main__':
    if '--actualizar-bd' in sys.argv or '--instalar-bd' in sys.argv:
        try:
            if '--instalar-bd' in sys.argv: install(getpass('Nueva contraseña de la clave maestra SQL: '))
            else: migrate()
            print('Esquema actualizado correctamente.')
        except ValueError as error:
            print(str(error)); sys.exit(1)
    elif '--crear-admin' in sys.argv:
        try:
            app.extensions['store'].create_admin(getpass('Contraseña del nuevo administrador: '))
            print('Administrador creado.')
        except ValueError as error:
            print(str(error))
            sys.exit(1)
    elif '--probar-conexion' in sys.argv:
        try:
            app.extensions['store'].refresh()
            print('Conexión correcta. Tablas consultadas.')
        except ValueError as error:
            print(str(error))
            sys.exit(1)
    else:
        app.run(host='127.0.0.1', port=5000)
