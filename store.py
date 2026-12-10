from datetime import date

class Store:
    def get(self, table, id):
        return next((r for r in self.data[table] if r['id'] == id), None)

    def require(self, table, id):
        record = self.get(table, id)
        if record is None:
            raise ValueError('El registro seleccionado no existe.')
        return record

    def plan_supply(self, id):
        request = self.require('solicitudes', id)
        if request['estado'] != 'Pendiente':
            raise ValueError('La solicitud ya fue surtida.')
        if not request['detalles'] or any(not d['alimento'] or not d['cantidad'] or d['cantidad'] <= 0 for d in request['detalles']):
            raise ValueError('La solicitud no tiene renglones válidos.')
        if any(s['solicitud'] == id for s in self.data.get('salidas', [])):
            raise ValueError('La solicitud ya tiene salidas registradas. Requiere revisión.')
        today = date.today().isoformat()
        remaining = {lot['id']: lot['existencia'] for lot in self.data['inventario']}
        plan = []
        for detail in request['detalles']:
            quantity = detail['cantidad']
            lots = sorted((lot for lot in self.data['inventario'] if lot['alimento'] == detail['alimento'] and lot['recepcion'] <= today <= lot['caducidad']), key=lambda lot: (lot['caducidad'], lot['id']))
            for lot in lots:
                take = min(quantity, remaining[lot['id']])
                if take:
                    plan.append((detail, lot, take))
                    remaining[lot['id']] -= take
                    quantity -= take
                if quantity == 0:
                    break
            if quantity:
                raise ValueError('Inventario insuficiente. No se realizó ninguna salida.')
        return plan

