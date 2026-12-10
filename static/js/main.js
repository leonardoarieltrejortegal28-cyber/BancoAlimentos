const details = document.querySelector('#details');
const add = document.querySelector('#add-detail');
function updateRemove() {
    if (!details) return;
    const rows = details.querySelectorAll('.detail-row');
    rows.forEach(row => row.querySelector('.remove-detail').disabled = rows.length === 1);
}
if (details && add) {
    add.addEventListener('click', () => {
        if (details.children.length < 100) details.append(document.querySelector('#detail-template').content.cloneNode(true));
        updateRemove();
    });
    details.addEventListener('click', event => {
        if (event.target.matches('.remove-detail') && details.children.length > 1) {
            event.target.closest('.detail-row').remove();
            updateRemove();
        }
    });
    updateRemove();
}
document.querySelectorAll('form[data-confirm]').forEach(form => form.addEventListener('submit', event => {
    if (!window.confirm(form.dataset.confirm)) event.preventDefault();
}));
document.querySelectorAll('.export').forEach(button => button.addEventListener('click', () => {
    const lines = Array.from(button.closest('.panel').querySelectorAll('tr')).filter(row => !row.querySelector('.empty')).map(row => Array.from(row.cells).map(cell => {
        let value = cell.textContent.trim();
        if (/^[=+\-@]/.test(value)) value = "'" + value;
        return '"' + value.replaceAll('"', '""') + '"';
    }).join(','));
    const url = URL.createObjectURL(new Blob(['\uFEFF' + lines.join('\r\n')], {type:'text/csv;charset=utf-8'}));
    const link = document.createElement('a');
    link.href = url;
    link.download = 'reporte.csv';
    link.click();
    URL.revokeObjectURL(url);
}));
const passwordToggle = document.querySelector('.password-toggle');
if (passwordToggle) passwordToggle.addEventListener('click', () => {
    const input = document.getElementById('password');
    const show = input.type === 'password';
    input.type = show ? 'text' : 'password';
    passwordToggle.textContent = show ? 'Ocultar' : 'Mostrar';
    passwordToggle.setAttribute('aria-pressed', String(show));
});
const mobileMenu = document.querySelector('.mobile-menu');
if (mobileMenu) mobileMenu.addEventListener('click', () => {
    const open = document.getElementById('sidebar').classList.toggle('open');
    mobileMenu.setAttribute('aria-expanded', String(open));
});
const summary = document.querySelector('#request-summary');
function refreshSummary() {
    if (!summary || !details) return;
    summary.replaceChildren();
    const heading = document.createElement('strong');
    heading.textContent = 'Resumen de la solicitud';
    summary.append(heading);
    const selected = Array.from(details.querySelectorAll('.detail-row')).filter(row => row.querySelector('select').value && Number(row.querySelector('input').value) > 0);
    if (!selected.length) {
        const line = document.createElement('div');
        line.textContent = 'Selecciona los alimentos y sus cantidades.';
        summary.append(line);
    }
    selected.forEach(row => {
        const select = row.querySelector('select');
        const line = document.createElement('div');
        line.textContent = select.selectedOptions[0].textContent + ' × ' + row.querySelector('input').value;
        summary.append(line);
    });
}
if (details) {
    details.addEventListener('input', refreshSummary);
    details.addEventListener('change', refreshSummary);
    new MutationObserver(refreshSummary).observe(details, {childList:true});
    refreshSummary();
}
document.querySelectorAll('.panel .filterable').forEach(table => {
    const panel = table.closest('.panel');
    const rows = Array.from(table.tBodies[0].rows).filter(row => !row.querySelector('.empty'));
    const search = panel.querySelector('.search');
    const state = panel.querySelector('.state-filter');
    if (!rows.length) return;
    const pagination = document.createElement('div');
    pagination.className = 'pagination';
    const count = document.createElement('span');
    count.setAttribute('aria-live', 'polite');
    const actions = document.createElement('div');
    const previous = document.createElement('button');
    const next = document.createElement('button');
    previous.type = next.type = 'button';
    previous.className = next.className = 'secondary';
    previous.textContent = 'Anterior';
    next.textContent = 'Siguiente';
    actions.append(previous, next);
    pagination.append(count, actions);
    table.closest('.table-wrap').after(pagination);
    let page = 0;
    const size = 8;
    function render() {
        const query = (search?.value || '').trim().toLocaleLowerCase();
        const filtered = rows.filter(row => row.textContent.toLocaleLowerCase().includes(query) && (!state?.value || row.querySelector('.tag')?.textContent.trim() === state.value));
        page = Math.max(0, Math.min(page, Math.ceil(filtered.length / size) - 1));
        const visible = new Set(filtered.slice(page * size, (page + 1) * size));
        rows.forEach(row => row.hidden = !visible.has(row));
        count.textContent = filtered.length ? `${page * size + 1}–${Math.min((page + 1) * size, filtered.length)} de ${filtered.length} registros` : 'Sin resultados';
        previous.disabled = page === 0;
        next.disabled = (page + 1) * size >= filtered.length;
    }
    search?.addEventListener('input', () => {page = 0; render();});
    state?.addEventListener('change', () => {page = 0; render();});
    previous.addEventListener('click', () => {page--; render();});
    next.addEventListener('click', () => {page++; render();});
    render();
});
const offerFood=document.querySelector('#offer-food');
const newFood=document.querySelector('#new-food');
const offerForm=document.querySelector('#donation-offer-form');
const offerCategory=document.querySelector('#offer-category');
const offerUnit=document.querySelector('#offer-unit');
const offerQuantity=document.querySelector('#offer-quantity');
const offerExpiry=document.querySelector('#offer-expiry');
const offerPolicy=document.querySelector('#offer-policy');
function normalizePolicyText(value){
    return String(value||'').normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase().trim();
}
function policyQuantityMax(unit){
    const value=normalizePolicyText(unit);
    return ['pieza','piezas','pza','pzas','paquete','paquetes','unidad','unidades'].includes(value)?1000:500;
}
function policyExpiryDays(category){
    const value=normalizePolicyText(category);
    if(['verdura','fruta','hortaliza','fresco'].some(word=>value.includes(word)))return 30;
    if(['lacteo','carne','pescado','refrigerado'].some(word=>value.includes(word)))return 14;
    if(['enlatado','conserva','seco','grano','abarrote','cereal','legumbre'].some(word=>value.includes(word)))return 730;
    return 365;
}
function addPolicyDays(isoDate,days){
    const base=new Date(`${isoDate}T00:00:00`);
    if(Number.isNaN(base.getTime()))return isoDate;
    base.setDate(base.getDate()+days);
    return `${base.getFullYear()}-${String(base.getMonth()+1).padStart(2,'0')}-${String(base.getDate()).padStart(2,'0')}`;
}
function toggleNewFood(){
    if(!offerFood||!newFood)return;
    const show=offerFood.value==='otro';
    newFood.hidden=!show;
    newFood.querySelectorAll('input,select').forEach(field=>{field.disabled=!show;field.required=show;});
}
function updateOfferPolicy(){
    if(!offerForm||!offerFood||!offerQuantity||!offerExpiry)return;
    const selected=offerFood.selectedOptions[0];
    const proposed=offerFood.value==='otro';
    const category=proposed?(offerCategory?.value||''):(selected?.dataset.category||'');
    const unit=proposed?(offerUnit?.value||''):(selected?.dataset.unit||'');
    const maximum=policyQuantityMax(unit);
    const days=policyExpiryDays(category);
    const today=offerForm.dataset.today;
    const maxDate=addPolicyDays(today,days);
    offerQuantity.max=String(maximum);
    offerExpiry.min=today;
    offerExpiry.max=maxDate;
    if(offerPolicy){
        const unitText=unit||'kg o litros';
        const categoryText=category||'categoría general';
        offerPolicy.textContent=`Máximo ${maximum} ${unitText} por oferta. Para ${categoryText}, la caducidad debe estar entre hoy y ${days} días; captura la fecha indicada en la etiqueta.`;
    }
}
if(offerFood){
    offerFood.addEventListener('change',()=>{toggleNewFood();updateOfferPolicy();});
    offerCategory?.addEventListener('input',updateOfferPolicy);
    offerUnit?.addEventListener('change',updateOfferPolicy);
    toggleNewFood();
    updateOfferPolicy();
}
if(offerForm){
    offerForm.addEventListener('submit',event=>{
        const maximum=Number(offerQuantity.max||500);
        const quantity=Number(offerQuantity.value);
        if(!Number.isInteger(quantity)||quantity<1||quantity>maximum){
            event.preventDefault();
            offerQuantity.setCustomValidity(`Ingresa una cantidad entera entre 1 y ${maximum}.`);
            offerQuantity.reportValidity();
        }else offerQuantity.setCustomValidity('');
        if(offerExpiry.value&&(offerExpiry.value<offerExpiry.min||offerExpiry.value>offerExpiry.max)){
            event.preventDefault();
            offerExpiry.setCustomValidity('La fecha está fuera del rango permitido para esta categoría. Verifica la etiqueta.');
            offerExpiry.reportValidity();
        }else offerExpiry.setCustomValidity('');
    });
    offerQuantity?.addEventListener('input',()=>offerQuantity.setCustomValidity(''));
    offerExpiry?.addEventListener('change',()=>offerExpiry.setCustomValidity(''));
}
const lotFood=document.querySelector('#lot-food');
const lotReceived=document.querySelector('#lot-received');
const lotQuantity=document.querySelector('#lot-quantity');
const lotExpiry=document.querySelector('#lot-expiry');
const lotPolicy=document.querySelector('#lot-policy');
function updateLotPolicy(){
    if(!lotFood||!lotQuantity||!lotExpiry)return;
    const selected=lotFood.selectedOptions[0];
    const category=selected?.dataset.category||'';
    const unit=selected?.dataset.unit||'';
    const maximum=policyQuantityMax(unit);
    const days=policyExpiryDays(category);
    const received=lotReceived?.value||lotExpiry.min;
    lotQuantity.max=String(maximum);
    lotExpiry.min=lotExpiry.dataset.today||lotExpiry.min;
    lotExpiry.max=addPolicyDays(received,days);
    if(lotPolicy)lotPolicy.textContent=`Máximo ${maximum} ${unit||'unidades'} por lote. Caducidad máxima: ${days} días desde la fecha de recepción; no se admiten alimentos vencidos.`;
}
if(lotFood){
    lotFood.addEventListener('change',updateLotPolicy);
    lotReceived?.addEventListener('change',updateLotPolicy);
    updateLotPolicy();
}
