import os
import re
from pathlib import Path
from contextlib import contextmanager
from dotenv import load_dotenv
import pyodbc

load_dotenv(Path(__file__).with_name('.env'))
pyodbc.pooling = False

PRINCIPALS = {'Administrador':'ba_admin','Almacenista':'ba_almacen','Representante':'ba_usr_representante','Donante':'ba_usr_donante','Publico':'ba_usr_publico'}

class DatabaseError(ValueError):
    pass

def quote(value):
    return '{' + str(value).replace('}', '}}') + '}'

def connect(database='BancoAlimentos', autocommit=False):
    server = os.getenv('DB_SERVER', '').strip()
    if not server:
        raise DatabaseError('Configura DB_SERVER en el archivo .env.')
    settings = {'DRIVER':os.getenv('DB_DRIVER','ODBC Driver 18 for SQL Server'),'SERVER':server,'DATABASE':database,'Encrypt':'yes','TrustServerCertificate':os.getenv('DB_TRUST_CERTIFICATE','no')}
    if os.getenv('DB_USER'):
        settings.update(UID=os.environ['DB_USER'],PWD=os.getenv('DB_PASSWORD',''))
    else:
        settings['Trusted_Connection']='yes'
    return pyodbc.connect(';'.join(k+'='+quote(v) for k,v in settings.items()),timeout=8,autocommit=autocommit)

def safe_error(error):
    raw=str(error)
    messages={51001:'Lote inválido.',51002:'Estado de solicitud inválido.',51003:'La solicitud no está completamente surtida.',51004:'No se modifican salidas confirmadas.',51005:'El lote no es elegible o no corresponde al alimento.',51006:'La cantidad supera lo solicitado.',51007:'Existencia insuficiente o inconsistente.',51008:'La contraseña requiere hash.',51009:'Correo ya registrado.',51010:'Datos de recepción inválidos.',51011:'Organización no autorizada.',51012:'Renglones inválidos.',51013:'La solicitud no está pendiente.',51014:'La solicitud ya tiene salidas.',51015:'La solicitud no tiene renglones válidos.',51016:'Inventario insuficiente. No se realizó ninguna salida.',51017:'Utiliza el surtido completo.',51018:'Donante no autorizado.',51019:'Cantidad o caducidad inválida.',51020:'Completa los datos del nuevo alimento.',51021:'La donación ya fue procesada o no existe.',51022:'No se puede recibir una donación caducada.',51023:'Indica el motivo de rechazo.',51025:'La cantidad supera el máximo permitido para la unidad seleccionada.',51026:'La caducidad supera el plazo permitido para la categoría del alimento. Verifica la fecha de la etiqueta.'}
    for code,message in messages.items():
        if re.search(r'\b'+str(code)+r'\b',raw):
            return message
    return 'SQL Server rechazó la operación. Comprueba la conexión, los permisos y los datos.'

@contextmanager
def transaction(role=None, actor=None, autocommit=False):
    connection=None
    try:
        connection=connect(autocommit=autocommit)
        cursor=connection.cursor()
        cursor.execute('SET NOCOUNT ON; SET XACT_ABORT ON; SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;')
        if actor is not None:
            cursor.execute("EXEC sys.sp_set_session_context @key=N'UsuarioID',@value=?",int(actor))
        if role:
            cursor.execute("EXECUTE AS USER = '"+PRINCIPALS[role]+"';")
        yield cursor
        if not autocommit:
            connection.commit()
    except pyodbc.Error as error:
        if connection is not None and not autocommit:
            try: connection.rollback()
            except pyodbc.Error: pass
        raise DatabaseError(safe_error(error)) from None
    except BaseException:
        if connection is not None and not autocommit:
            connection.rollback()
        raise
    finally:
        if connection is not None:
            connection.close()

def rows(cursor,statement,*params):
    cursor.execute(statement,*params)
    while cursor.description is None:
        if not cursor.nextset():
            raise DatabaseError('No se obtuvo el resultado esperado.')
    columns=[column[0] for column in cursor.description]
    return [dict(zip(columns,row)) for row in cursor.fetchall()]

def scalar(cursor,statement,*params):
    result=rows(cursor,statement,*params)
    return next(iter(result[0].values())) if result else None

def batches(path):
    text=Path(path).read_text(encoding='utf-8-sig')
    text=re.sub(r'^:ON ERROR EXIT\s*$', '',text,flags=re.M|re.I)
    return [s.strip() for s in re.split(r'^\s*GO\s*$',text,flags=re.M|re.I) if s.strip()]

def migrate():
    with transaction() as c:
        for i,batch in enumerate(batches(Path(__file__).parent/'sql'/'01_actualizar.sql'),1):
            try:
                c.execute(batch)
                while c.nextset(): pass
            except pyodbc.Error as error:
                raise DatabaseError(f'Actualización revertida en lote {i}. Código SQL: {error.args[0] if error.args else "desconocido"}. Revisa el mensaje en SSMS o solicita soporte.') from None

def install(password):
    if len(password)<12:
        raise ValueError('Usa una contraseña de clave maestra de al menos 12 caracteres.')
    connection=connect('master',autocommit=True)
    try:
        c=connection.cursor()
        if scalar(c,"SELECT DB_ID('BancoAlimentos')") is not None:
            raise DatabaseError('BancoAlimentos ya existe. Usa --actualizar-bd.')
        c.execute('CREATE DATABASE BancoAlimentos')
    finally:
        connection.close()
    with transaction() as c:
        for batch in batches(Path(__file__).parent/'sql'/'00_base_nueva.sql'):
            c.execute(batch.replace('__CLAVE_MAESTRA__',password.replace("'","''")))
            while c.nextset(): pass
    migrate()
