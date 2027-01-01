from django.shortcuts import render, redirect, get_object_or_404
from django.db import models
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse, HttpResponse
from django.views.decorators.http import require_POST
from django.template.loader import render_to_string
from django.urls import reverse
from django.core.cache import cache
from django.utils.html import format_html
from django.utils.formats import number_format
from django.utils import timezone, translation
from django.utils.translation import gettext_lazy as _, gettext as _eager
from django.contrib import messages
from .services import SimulationEngine
from .services_risk import calculate_protection_audit
from django.contrib.contenttypes.models import ContentType
from .models import (
    PropertyComponent,
    Asset, CashFlowSource, OneTimeEvent, Pension, Category, InsurancePolicy,
    ImportBatch, PendingTransaction, ImportFilter, ProcessedTransactionHash, AssetSnapshot, PhysicalAsset
)
from .forms import BankImportForm, AssetForm, PhysicalAssetForm, InsurancePolicyForm
from core.models import UserProfile, get_default_dashboard_config
from .import_services import ExcelParserService
from django.core.serializers.json import DjangoJSONEncoder
from django.conf import settings
from django.core.files.storage import default_storage
import json
import os
import datetime
import requests
from decimal import Decimal

@login_required
def ai_status(request):
    """Hidden diagnostic view to check AI key status."""
    groq_ok = bool(getattr(settings, 'GROQ_API_KEY', None))
    gemini_ok = bool(getattr(settings, 'GEMINI_API_KEY', None))
    
    groq_ping = "N/A"
    if groq_ok:
        try:
            r = requests.get("https://api.groq.com/openai/v1/models", 
                             headers={"Authorization": f"Bearer {settings.GROQ_API_KEY}"},
                             timeout=5)
            groq_ping = "Online" if r.status_code == 200 else f"Error {r.status_code}"
        except:
            groq_ping = "Offline"

    return render(request, 'finance/ai_status.html', {
        'groq_ok': groq_ok,
        'gemini_ok': gemini_ok,
        'groq_ping': groq_ping,
        'debug_mode': settings.DEBUG
    })
import threading
import time
from django.core.cache import cache
from decimal import Decimal

# Define available charts and their default properties
AVAILABLE_CHARTS = {
    'net_worth_chart': {
        'title': _('Net Worth Forecast'), 'type': 'line', 'default_width': 12, 'default_height': 'medium',
        'description': _('CHART_DESC_NET_WORTH')
    },
    'income_evolution_chart': {
        'title': _('Income & One-Time Effects'), 'type': 'bar', 'default_width': 12, 'default_height': 'medium',
        'description': _('CHART_DESC_INCOME_EVOLUTION')
    },
    'cashflow_chart': {
        'title': _('Cash Flow Analysis'), 'type': 'bar', 'default_width': 6, 'default_height': 'medium',
        'description': _('CHART_DESC_CASH_FLOW')
    },
    'expense_evolution_chart': {
        'title': _('Expense Evolution'), 'type': 'line', 'default_width': 6, 'default_height': 'medium',
        'description': _('CHART_DESC_EXPENSE_EVOLUTION')
    },
    'inflation_monitor_chart': {
        'title': _('Inflation Monitor'), 'type': 'line', 'default_width': 6, 'default_height': 'medium',
        'description': _('CHART_DESC_INFLATION_MONITOR')
    },
    'budget_pie_chart': {
        'title': _('Monthly Budget'), 'type': 'pie', 'default_width': 6, 'default_height': 'medium',
        'description': _('CHART_DESC_BUDGET_PIE')
    },
    'asset_allocation_chart': {
        'title': _('Asset Allocation'), 'type': 'doughnut', 'default_width': 6, 'default_height': 'medium',
        'description': _('CHART_DESC_ASSET_ALLOCATION')
    },
    'loan_evolution_chart': {
        'title': _('Loan Balance Trend'), 'type': 'line', 'default_width': 6, 'default_height': 'medium',
        'description': _('CHART_DESC_LOAN_EVOLUTION')
    },
    'real_estate_forecast_chart': {
        'title': _('Real Estate Trend'), 'type': 'line', 'default_width': 6, 'default_height': 'medium',
        'description': _('CHART_DESC_REAL_ESTATE')
    },
    'physical_asset_forecast_chart': {
        'title': _('Physical Assets Trend'), 'type': 'line', 'default_width': 6, 'default_height': 'medium',
        'description': _('CHART_DESC_PHYSICAL_ASSETS')
    },
    'liquid_pension_forecast_chart': {
        'title': _('Liquidity & Pension'), 'type': 'line', 'default_width': 6, 'default_height': 'medium',
        'description': _('CHART_DESC_LIQUID_PENSION')
    },
    'upcoming_dates_widget': {
        'title': _('Important Dates & Deadlines'), 'type': 'table', 'default_width': 12, 'default_height': 'small',
        'description': _('WIDGET_DESC_UPCOMING_DATES')
    },
    'income_table_widget': {
        'title': _('Income Table'), 'type': 'table', 'default_width': 6, 'default_height': 'small',
        'description': _('WIDGET_DESC_INCOME_TABLE')
    },
    'expense_table_widget': {
        'title': _('Expense Table'), 'type': 'table', 'default_width': 6, 'default_height': 'small',
        'description': _('WIDGET_DESC_EXPENSE_TABLE')
    },
    'asset_table_widget': {
        'title': _('Asset Table'), 'type': 'table', 'default_width': 6, 'default_height': 'small',
        'description': _('WIDGET_DESC_ASSET_TABLE')
    },
    'pension_table_widget': {
        'title': _('Pension Table'), 'type': 'table', 'default_width': 6, 'default_height': 'small',
        'description': _('WIDGET_DESC_PENSION_TABLE')
    },
    'event_table_widget': {
        'title': _('One-Time Event Table'), 'type': 'table', 'default_width': 6, 'default_height': 'small',
        'description': _('WIDGET_DESC_EVENT_TABLE')
    },
    'loan_table_widget': {
        'title': _('Loan Table'), 'type': 'table', 'default_width': 6, 'default_height': 'small',
        'description': _('WIDGET_DESC_LOAN_TABLE')
    },
}

SUMMARY_WIDGETS = {
    'current_assets': {
        'title': _('Current Assets'), 'default_bg': '#0d6efd', 'default_text': '#ffffff', 'icon': 'bi-wallet2',
        'description': _('SUMMARY_DESC_ASSETS')
    },
    'monthly_income': {
        'title': _('Monthly Income'), 'default_bg': '#198754', 'default_text': '#ffffff', 'icon': 'bi-graph-up-arrow',
        'description': _('SUMMARY_DESC_INCOME')
    },
    'monthly_expenses': {
        'title': _('Monthly Expenses'), 'default_bg': '#dc3545', 'default_text': '#ffffff', 'icon': 'bi-graph-down-arrow',
        'description': _('SUMMARY_DESC_EXPENSES')
    },
    'total_pensions': {
        'title': _('Pension Capital'), 'default_bg': '#0dcaf0', 'default_text': '#ffffff', 'icon': 'bi-bank',
        'description': _('SUMMARY_DESC_PENSION')
    },
    'expected_payout': {
        'title': _('Target Monthly Pension'), 'default_bg': '#6f42c1', 'default_text': '#ffffff', 'icon': 'bi-bullseye',
        'description': _('SUMMARY_DESC_TARGET_PENSION')
    },
    'current_pension_payout': {
        'title': _('Current Pension'), 'default_bg': '#fd7e14', 'default_text': '#ffffff', 'icon': 'bi-cash-stack',
        'description': _('SUMMARY_DESC_CURRENT_PENSION')
    },
    'total_physical_assets': {
        'title': _('Physical Assets'), 'default_bg': '#8a2be2', 'default_text': '#ffffff', 'icon': 'bi-car-front',
        'description': _('SUMMARY_DESC_PHYSICAL_ASSETS')
    },
    'total_real_estate': {
        'title': _('Real Estate'), 'default_bg': '#20c997', 'default_text': '#ffffff', 'icon': 'bi-house-heart',
        'description': _('SUMMARY_DESC_REAL_ESTATE')
    },
    'total_combined_assets': {
        'title': _('Total Wealth'), 'default_bg': '#ffc107', 'default_text': '#212529', 'icon': 'bi-pie-chart',
        'description': _('SUMMARY_DESC_TOTAL_WEALTH')
    },
    'total_debts': {
        'title': _('Total Debts'), 'default_bg': '#343a40', 'default_text': '#ffffff', 'icon': 'bi-credit-card-2-front',
        'description': _('SUMMARY_DESC_DEBTS')
    },
    # Unified Subpage KPI Cards (opt-in via Dashboard Configurator, default_visible=False)
    'emergency_runway': {
        'title': _('Notgroschen-Reichweite'), 'default_bg': '#198754', 'default_text': '#ffffff', 'icon': 'bi-shield-check',
        'default_visible': False,
        'description': _('Zeigt, wie viele Monate dein liquides Vermögen am gewählten Stichtag die laufenden Monatsausgaben deckt (reagiert live auf Zeitreise & Stresstest).')
    },
    'disability_gap': {
        'title': _('BU-Versorgungslücke'), 'default_bg': '#fd7e14', 'default_text': '#ffffff', 'icon': 'bi-heart-pulse',
        'default_visible': False,
        'description': _('Monatliche Absicherungslücke bei Berufsunfähigkeit nach der 80-%-Netto-Regel unter Berücksichtigung von privater BU und DRV-Erwerbsminderungsrente.')
    },
    'survivor_gap': {
        'title': _('Hinterbliebenen-Lücke'), 'default_bg': '#dc3545', 'default_text': '#ffffff', 'icon': 'bi-people',
        'default_visible': False,
        'description': _('Empfohlenes Todesfallkapital (3×/5× Jahresnetto + aktuelle Kredit-Restschuld am Stichtag) abzüglich vorhandener Risikolebensversicherungen.')
    },
    'cash_reserve_status': {
        'title': _('Physische Bargeldreserve'), 'default_bg': '#20c997', 'default_text': '#ffffff', 'icon': 'bi-cash-coin',
        'default_visible': False,
        'description': _('Erfasster physischer Barbestand (Zuhause/Tresor) im Vergleich zum Haushalts-Richtwert für Strom- und Kartenausfälle.')
    },
    'tax_annual_estimated': {
        'title': _('Geschätzte Jahressteuer'), 'default_bg': '#0d6efd', 'default_text': '#ffffff', 'icon': 'bi-bank2',
        'default_visible': False,
        'description': _('Ganzheitliche Einkommensteuer-Prognose für das gewählte Simulationsjahr (inkl. Tarif, Kinder, Rentner-Kohorte, Anlage V & Bescheid-Kalibrierung).')
    },
    'real_estate_equity': {
        'title': _('Immobilien-Netto-EK'), 'default_bg': '#6f42c1', 'default_text': '#ffffff', 'icon': 'bi-house-check',
        'default_visible': False,
        'description': _('Immobilien-Verkehrswert abzüglich Restschuld am gewählten Stichtag inklusive Beleihungsauslauf (LTV %).')
    },
    'renovation_reserve_monthly': {
        'title': _('Sanierungs-Rücklage'), 'default_bg': '#0dcaf0', 'default_text': '#212529', 'icon': 'bi-tools',
        'default_visible': False,
        'description': _('Empfohlene monatliche Instandhaltungsrücklage aus dem 20-Jahres-Sanierungsfahrplan deiner Immobilien-Bauteile.')
    },
}

_default_cfg = get_default_dashboard_config()
DEFAULT_LAYOUT = _default_cfg['layout']
DEFAULT_SUMMARY_LAYOUT = _default_cfg['summary_layout']

@login_required
def save_card_config_view(request):
    """
    Saves dashboard and module card configurations for the user profile.
    Accepts both AJAX and standard POST form submissions.
    """
    if request.method != 'POST':
        return redirect('finance:dashboard')

    profile = request.user.profile
    dashboard_config = profile.dashboard_config or {}

    try:
        if request.POST.get('layout_json'):
            dashboard_config['layout'] = json.loads(request.POST.get('layout_json'))
        if request.POST.get('summary_layout_json'):
            dashboard_config['summary_layout'] = json.loads(request.POST.get('summary_layout_json'))
        if request.POST.get('simulation_panel_json'):
            dashboard_config['simulation_panel'] = json.loads(request.POST.get('simulation_panel_json'))
        if request.POST.get('card_groups_json'):
            dashboard_config['card_groups'] = json.loads(request.POST.get('card_groups_json'))

        profile.dashboard_config = dashboard_config
        profile.save()
    except Exception as e:
        if request.headers.get('x-requested-with') == 'XMLHttpRequest' or 'application/json' in request.content_type:
            return JsonResponse({'status': 'error', 'message': str(e)}, status=400)

    if request.headers.get('x-requested-with') == 'XMLHttpRequest' or 'application/json' in request.content_type:
        return JsonResponse({'status': 'success'})

    next_url = request.POST.get('next') or request.META.get('HTTP_REFERER') or reverse('finance:dashboard')
    return redirect(next_url)


@login_required
def dashboard_view(request):
    user = request.user
    profile, created = UserProfile.objects.get_or_create(user=user)
    
    # Redirect to Erst-Einrichtungs-Wizard on first start unless hidden by user
    if request.GET.get('hide_wizard') == '1' and not profile.hide_wizard_on_start:
        profile.hide_wizard_on_start = True
        profile.save(update_fields=['hide_wizard_on_start'])

    if not profile.hide_wizard_on_start and request.GET.get('skip_wizard') != '1' and request.method != 'POST' and not request.headers.get('HX-Request'):
        return redirect('finance:setup_wizard')
    
    # Helper for safe merging of defaults
    def safe_merge(user_data, defaults):
        if not user_data: return defaults
        return {**defaults, **user_data}

    # 0. Ensure specific categories exist for the split pension view
    Category.objects.get_or_create(slug='gesetzliche-rente', defaults={'name': _('State Pension'), 'color': '#0d6efd', 'is_system': True})
    Category.objects.get_or_create(slug='private-kapital-rente', defaults={'name': _('Private Pension'), 'color': '#0dcaf0', 'is_system': True})

    # Initialize or get Dashboard Config
    dashboard_config = profile.dashboard_config or {}

    # --- 0. Handle Configuration Updates FIRST (Post-Redirect-Get pattern or early update) ---
    if request.method == 'POST' and 'config_update' in request.POST:
        try:
            if request.POST.get('layout_json'):
                dashboard_config['layout'] = json.loads(request.POST.get('layout_json'))
            if request.POST.get('summary_layout_json'):
                dashboard_config['summary_layout'] = json.loads(request.POST.get('summary_layout_json'))
            if request.POST.get('simulation_panel_json'):
                dashboard_config['simulation_panel'] = json.loads(request.POST.get('simulation_panel_json'))
            if request.POST.get('card_groups_json'):
                dashboard_config['card_groups'] = json.loads(request.POST.get('card_groups_json'))
            
            profile.dashboard_config = dashboard_config
            profile.save()
            # We continue so the rest of the view uses the UPDATED dashboard_config
        except json.JSONDecodeError:
            pass
    
    # 2. Extract configurations with safe defaults
    layout = dashboard_config.get('layout', DEFAULT_LAYOUT)

    summary_layout = dashboard_config.get('summary_layout', DEFAULT_SUMMARY_LAYOUT)

    # Ensure all available summary widgets are in the layout (auto-add missing ones)
    existing_ids = [item['id'] for item in summary_layout]
    for widget_id, widget_info in SUMMARY_WIDGETS.items():
        if widget_id not in existing_ids:
            summary_layout.append({
                'id': widget_id,
                'visible': False, 
                'bg_color': widget_info.get('default_bg', 'var(--app-card-bg)'),
                'text_color': widget_info.get('default_text', 'var(--app-card-color)'),
                'order': len(summary_layout) + 1
            })

    # Ensure all available charts are in the layout (auto-add missing ones)
    existing_chart_ids = [item['id'] for item in layout]
    for chart_id, chart_info in AVAILABLE_CHARTS.items():
        if chart_id not in existing_chart_ids:
            layout.append({
                'id': chart_id,
                'visible': False,
                'width': chart_info.get('default_width', 6),
                'height': chart_info.get('default_height', 'small'),
                'order': len(layout) + 1
            })

    simulation_config = {
        'bg_color': profile.background_color or '#ffffff', 
        'text_color': profile.text_color or '#212529',
        'header_bg_color': profile.primary_color or '#0d6efd',
        'header_text_color': '#ffffff'
    }

    table_config = {
        'header_bg_color': profile.table_header_bg_color or 'var(--app-primary)', 
        'header_text_color': profile.table_header_text_color or '#ffffff',
        'filter_bg_color': profile.table_filter_bg_color or 'rgba(0,0,0,0.05)',
        'body_bg_color': profile.table_body_bg_color or 'var(--app-card-bg)',
        'body_text_color': profile.table_body_text_color or 'var(--app-card-color)',
        'border_color': profile.table_border_color or 'rgba(0,0,0,0.1)',
    }
    
    # Remove old widgets that no longer exist
    layout = [item for item in layout if item['id'] not in ('net_worth_widget', 'projected_wealth_widget')]
    
    # Ensure all available charts are in the layout (if new ones added)
    existing_ids = [item['id'] for item in layout]
    for char_id, char_def in AVAILABLE_CHARTS.items():
        if char_id not in existing_ids:
            layout.append({
                'id': char_id, 
                'width': char_def['default_width'], 
                'height': char_def['default_height'], 
                'visible': True, 
                'order': 99,
                'bg_color': '#ffffff',
                'text_color': '#212529'
            })
            
    # Sort by order
    layout.sort(key=lambda x: x.get('order', 99))
    summary_layout.sort(key=lambda x: x.get('order', 99))


    # Simulation Params from Profile (with safe fallbacks for missing columns or NULL values)
    def get_safe_profile_val(profile_obj, field, default):
        val = getattr(profile_obj, field, default)
        if val is None:
            return float(default)
        return float(val)

    profile_params = {
        'inflation_rate': get_safe_profile_val(profile, 'inflation_rate', 2.0),
        'salary_increase': get_safe_profile_val(profile, 'salary_increase', 1.5),
        'pension_increase': get_safe_profile_val(profile, 'pension_increase', 1.0),
        'investment_return_offset': get_safe_profile_val(profile, 'investment_return_offset', 0.0),
        'real_estate_growth_rate': get_safe_profile_val(profile, 'real_estate_growth_rate', 0.0),
    }
    
    simulation_params = profile_params.copy()
    current_today = timezone.now().date()
    simulation_params['stichtag'] = current_today
    default_risk_start = current_today.replace(day=1).strftime('%Y-%m-%d')
    default_risk_scenario = {
        'type': 'none',
        'person': 'primary',
        'start_date': default_risk_start,
        'duration_months': 24,
        'pause_savings': False,
        'include_private_insurance': False,
        'emergency_amount': 50000.0,
        'crash_pct': 40.0,
        'interest_shock_pct': 3.5,
    }
    simulation_params['risk_scenario'] = default_risk_scenario.copy()

    # Session handling for persistent active simulation state
    if request.GET.get('reset_simulation'):
        if 'active_simulation' in request.session:
            del request.session['active_simulation']
        simulation_params = profile_params.copy()
        simulation_params['stichtag'] = current_today
        simulation_params['risk_scenario'] = default_risk_scenario.copy()
    elif request.method == 'POST' and 'config_update' not in request.POST:
        # Handle Simulation Update from POST form
        def safe_float(val, default):
            try: return float(val) if val is not None and val != '' else default
            except (ValueError, TypeError): return default
                
        simulation_params['inflation_rate'] = safe_float(request.POST.get('inflation_rate'), profile_params['inflation_rate'])
        simulation_params['salary_increase'] = safe_float(request.POST.get('salary_increase'), profile_params['salary_increase'])
        simulation_params['pension_increase'] = safe_float(request.POST.get('pension_increase'), profile_params['pension_increase'])
        simulation_params['investment_return_offset'] = safe_float(request.POST.get('investment_return_offset'), profile_params['investment_return_offset'])
        simulation_params['real_estate_growth_rate'] = safe_float(request.POST.get('real_estate_growth_rate'), profile_params['real_estate_growth_rate'])
        
        stichtag_raw = request.POST.get('stichtag') or request.GET.get('stichtag')
        if stichtag_raw:
            try:
                simulation_params['stichtag'] = datetime.datetime.strptime(stichtag_raw, '%Y-%m-%d').date()
            except (ValueError, TypeError):
                simulation_params['stichtag'] = current_today

        risk_type = request.POST.get('risk_scenario_type', 'none')
        if risk_type not in {'none', 'job_loss', 'disability', 'partner_death', 'market_crash', 'interest_shock', 'emergency_expense'}:
            risk_type = 'none'
        try:
            risk_dur = max(1, min(120, int(request.POST.get('risk_scenario_duration') or 24)))
        except (TypeError, ValueError):
            risk_dur = 24
        simulation_params['risk_scenario'] = {
            'type': risk_type,
            'person': request.POST.get('risk_scenario_person') if request.POST.get('risk_scenario_person') in {'primary', 'partner'} else 'primary',
            'start_date': request.POST.get('risk_scenario_start_date') or default_risk_start,
            'duration_months': risk_dur,
            'pause_savings': request.POST.get('risk_scenario_pause_savings') in {'on', 'true', '1', 'True'},
            'include_private_insurance': request.POST.get('risk_scenario_include_private_insurance') in {'on', 'true', '1', 'True'},
            'emergency_amount': safe_float(request.POST.get('risk_scenario_emergency_amount'), 50000.0),
            'crash_pct': safe_float(request.POST.get('risk_scenario_crash_pct'), 40.0),
            'interest_shock_pct': safe_float(request.POST.get('risk_scenario_interest_shock_pct'), 3.5),
        }
        # If stress test starts after current stichtag, advance stichtag to crisis start so KPI cards & pie charts show the crisis impact immediately
        if risk_type != 'none':
            try:
                r_start_dt = datetime.datetime.strptime(simulation_params['risk_scenario']['start_date'], '%Y-%m-%d').date()
                if simulation_params['stichtag'].replace(day=1) < r_start_dt.replace(day=1):
                    simulation_params['stichtag'] = r_start_dt
            except Exception:
                pass

        # Check if parameters actually differ from profile defaults
        param_diff = any(
            abs(float(simulation_params[k]) - float(profile_params[k])) > 0.001
            for k in profile_params
        )
        stichtag_diff = simulation_params['stichtag'].replace(day=1) != current_today.replace(day=1)
        risk_diff = simulation_params['risk_scenario']['type'] != 'none'
        
        if param_diff or stichtag_diff or risk_diff:
            sess_params = {k: float(v) for k, v in simulation_params.items() if k not in {'stichtag', 'risk_scenario'}}
            sess_params['stichtag'] = simulation_params['stichtag'].strftime('%Y-%m-%d')
            sess_params['risk_scenario'] = simulation_params['risk_scenario']
            request.session['active_simulation'] = sess_params
        else:
            if 'active_simulation' in request.session:
                del request.session['active_simulation']
    elif 'active_simulation' in request.session:
        # Restore active simulation parameters from session
        sess = request.session['active_simulation']
        for k in profile_params:
            if k in sess:
                simulation_params[k] = float(sess[k])
        if 'stichtag' in sess:
            try:
                simulation_params['stichtag'] = datetime.datetime.strptime(sess['stichtag'], '%Y-%m-%d').date()
            except (ValueError, TypeError):
                simulation_params['stichtag'] = current_today
        if isinstance(sess.get('risk_scenario'), dict):
            simulation_params['risk_scenario'] = {**default_risk_scenario, **sess['risk_scenario']}

    # Final check if active simulation differs from defaults
    param_diff = any(
        abs(float(simulation_params[k]) - float(profile_params[k])) > 0.001
        for k in profile_params
    )
    stichtag_diff = simulation_params['stichtag'].replace(day=1) != current_today.replace(day=1)
    risk_scenario_active = simulation_params['risk_scenario']['type'] != 'none'
    is_simulation_active = param_diff or stichtag_diff or risk_scenario_active

    # Charts affected by simulation parameters (future projections and forecast models)
    affected_charts = [
        'net_worth_chart',
        'cashflow_chart',
        'income_evolution_chart',
        'expense_evolution_chart',
        'inflation_monitor_chart',
        'real_estate_forecast_chart',
        'physical_asset_forecast_chart',
        'liquid_pension_forecast_chart',
        'loan_evolution_chart',
        'asset_table_widget',
        'income_table_widget',
        'expense_table_widget',
        'pension_table_widget',
    ]

    engine = SimulationEngine(user, simulation_params)
    forecast_data = engine.get_forecast()

    # Optional Baseline comparison when a stress / risk scenario is active
    baseline_yearly = {}
    baseline_forecast = []
    if risk_scenario_active:
        baseline_params = {**simulation_params, 'risk_scenario': {'type': 'none'}}
        baseline_forecast = SimulationEngine(user, baseline_params).get_forecast()
        for bd in baseline_forecast:
            byr = bd['date'].year
            if byr not in baseline_yearly:
                baseline_yearly[byr] = {
                    'month_count': 0,
                    'nominal_net_worth': 0,
                    'real_net_worth': 0,
                    'liquid_nominal': 0,
                    'pension_nominal': 0,
                    'real_estate_nominal': 0,
                    'monthly_income': 0,
                    'monthly_expenses': 0,
                    'one_time_total': 0,
                }
            b_bucket = baseline_yearly[byr]
            b_bucket['month_count'] += 1
            b_bucket['nominal_net_worth'] = bd.get('nominal_net_worth', 0)
            b_bucket['real_net_worth'] = bd.get('real_net_worth', 0)
            b_bucket['liquid_nominal'] = float(bd.get('asset_total', 0) + bd.get('accumulated_cash', 0))
            b_bucket['pension_nominal'] = float(bd.get('pension_total', 0))
            b_bucket['real_estate_nominal'] = float(bd.get('real_estate_total', 0))
            b_bucket['monthly_income'] += bd['monthly_income']
            b_bucket['monthly_expenses'] += bd['monthly_expenses']
            b_bucket['one_time_total'] += bd.get('one_time_impact', 0)
        for b_bucket in baseline_yearly.values():
            bm_cnt = b_bucket.get('month_count', 12)
            if 0 < bm_cnt < 12:
                b_scale = 12.0 / float(bm_cnt)
                b_bucket['monthly_income'] = round(float(b_bucket['monthly_income']) * b_scale, 2)
                b_bucket['monthly_expenses'] = round(float(b_bucket['monthly_expenses']) * b_scale, 2)
    
    # Prepare Chart Data
    yearly_buckets = {}
    
    # 1. Aggregate everything by year
    for d in forecast_data:
        year = d['date'].year
        if year not in yearly_buckets:
            yearly_buckets[year] = {
                'date': d['date'], # Sample date for month/day checks
                'month_count': 0,
                'nominal_net_worth': 0,
                'real_net_worth': 0,
                'monthly_income': 0,
                'monthly_expenses': 0,
                'loan_total': 0,
                'loan_balances': {},
                'one_time_events': [],
                'one_time_total': 0,
                'category_breakdown': {},
                'income_category_breakdown': {},
                'debug_breakdown': {},
            }
        
        bucket = yearly_buckets[year]
        bucket['month_count'] += 1
        # Net worth is a point-in-time value, take the last one of the year
        bucket['nominal_net_worth'] = d.get('nominal_net_worth', 0)
        bucket['real_net_worth'] = d.get('real_net_worth', 0)
        bucket['pension_total'] = d.get('pension_total', 0)
        bucket['real_pension_total'] = d.get('real_pension_total', 0)
        bucket['asset_total'] = d.get('asset_total', 0)
        bucket['real_asset_total'] = d.get('real_asset_total', 0)
        bucket['accumulated_cash'] = d.get('accumulated_cash', 0)
        bucket['real_accumulated_cash'] = d.get('real_accumulated_cash', 0)
        bucket['physical_asset_total'] = d.get('physical_asset_total', 0)
        bucket['physical_asset_real_total'] = d.get('real_physical_asset_total', 0)
        bucket['real_estate_total'] = d.get('real_estate_total', 0)
        bucket['real_estate_real_total'] = d.get('real_real_estate_total', 0)
        
        # Totals for the year
        bucket['monthly_income'] += d['monthly_income']
        bucket['monthly_expenses'] += d['monthly_expenses']
        bucket['loan_total'] = d.get('loan_total', 0) # Snap to last month of year
        bucket['one_time_total'] += d.get('one_time_impact', 0)
        
        # Category Breakdowns (Sum up)
        for cat, val in d['category_breakdown'].items():
            bucket['category_breakdown'][cat] = bucket['category_breakdown'].get(cat, 0) + val
        for cat, val in d['income_category_breakdown'].items():
            bucket['income_category_breakdown'][cat] = bucket['income_category_breakdown'].get(cat, 0) + val
            
        # Debug Breakdown (Detailed items)
        for cat, items in d.get('debug_breakdown', {}).items():
            if cat not in bucket['debug_breakdown']:
                bucket['debug_breakdown'][cat] = {}
            for item_name, val in items.items():
                bucket['debug_breakdown'][cat][item_name] = bucket['debug_breakdown'][cat].get(item_name, 0) + val
            
        # Loan Balances (Snapshot at end of year)
        if 'loan_balances' in d:
            bucket['loan_balances'] = d['loan_balances']

        # One Time Events
        if d['one_time_events']:
            bucket['one_time_events'].extend(d['one_time_events'])

    # Normalize partial start/end years (e.g. 10-month start year) to full 12-month annual rate for flow metrics
    for bucket in yearly_buckets.values():
        m_cnt = bucket.get('month_count', 12)
        if 0 < m_cnt < 12:
            scale = 12.0 / float(m_cnt)
            bucket['monthly_income'] = round(float(bucket['monthly_income']) * scale, 2)
            bucket['monthly_expenses'] = round(float(bucket['monthly_expenses']) * scale, 2)
            bucket['category_breakdown'] = {
                k: round(float(v) * scale, 2) for k, v in bucket['category_breakdown'].items()
            }
            bucket['income_category_breakdown'] = {
                k: round(float(v) * scale, 2) for k, v in bucket['income_category_breakdown'].items()
            }
            bucket['debug_breakdown'] = {
                cat: {ik: round(float(iv) * scale, 2) for ik, iv in items.items()}
                for cat, items in bucket['debug_breakdown'].items()
            }

    sorted_years = sorted(yearly_buckets.keys())
    
    labels_yearly = []
    net_worth_nominal = []
    net_worth_real = []
    pension_yearly = []
    pension_real_yearly = []
    liquid_assets_yearly = []
    liquid_assets_real_yearly = []
    physical_asset_yearly = []
    physical_asset_real_yearly = []
    real_estate_yearly = []
    real_estate_real_yearly = []
    income_yearly = []
    expenses_yearly = []
    net_savings_yearly = []
    one_time_yearly = []
    one_time_tooltips = []
    
    birth_date = profile.birth_date

    for year in sorted_years:
        bucket = yearly_buckets[year]
        d_date = bucket['date']
        
        # Label with Age
        label = str(year)
        if birth_date:
            age = year - birth_date.year - ((d_date.month, d_date.day) < (birth_date.month, birth_date.day))
            label = f"{year} ({age})"
        labels_yearly.append(label)
        
        net_worth_nominal.append(float(bucket['nominal_net_worth']))
        net_worth_real.append(float(bucket['real_net_worth']))
        pension_yearly.append(float(bucket['pension_total']))
        pension_real_yearly.append(float(bucket['real_pension_total']))
        
        # Combine base assets and accumulated cash for "Liquid Assets" line
        liquid_nominal = float(bucket['asset_total'] + bucket['accumulated_cash'])
        liquid_real = float(bucket['real_asset_total'] + bucket['real_accumulated_cash'])
        liquid_assets_yearly.append(liquid_nominal)
        liquid_assets_real_yearly.append(liquid_real)
        
        physical_asset_yearly.append(float(bucket['physical_asset_total']))
        physical_asset_real_yearly.append(float(bucket['physical_asset_real_total']))
        real_estate_yearly.append(float(bucket['real_estate_total']))
        real_estate_real_yearly.append(float(bucket['real_estate_real_total']))
        
        income_yearly.append(float(bucket['monthly_income']))
        expenses_yearly.append(-float(bucket['monthly_expenses']))
        net_savings_yearly.append(float(bucket['monthly_income'] - bucket['monthly_expenses'] + bucket['one_time_total']))
        
        one_time_yearly.append(float(bucket['one_time_total']))
        one_time_tooltips.append(bucket['one_time_events'])

    # Categories for stacked charts
    income_categories = set()
    expense_categories = set()
    for year in sorted_years:
        income_categories.update(yearly_buckets[year]['income_category_breakdown'].keys())
        expense_categories.update(yearly_buckets[year]['category_breakdown'].keys())
    
    from core.theme_engine import get_harmonized_category_maps, get_profile_theme_palette
    category_color_map, _unused_by_id = get_harmonized_category_maps(profile)
    theme_states = get_profile_theme_palette(profile).get('states', [])
    fallback_colors = [s['hex'] for s in theme_states if s.get('index') != 7] or ['#0d6efd', '#6610f2', '#6f42c1', '#d63384', '#dc3545', '#fd7e14', '#ffc107', '#198754', '#20c997', '#0dcaf0']

    income_evo_datasets = []
    for idx, cat in enumerate(sorted(list(income_categories))):
        cat_data = [float(yearly_buckets[y]['income_category_breakdown'].get(cat, 0)) for y in sorted_years]
        color = category_color_map.get(cat, fallback_colors[idx % len(fallback_colors)])
        income_evo_datasets.append({
            'label': cat,
            'data': cat_data,
            'backgroundColor': color,
            'stack': 'income',
        })
    
    # Filter out income categories that are entirely zero
    income_evo_datasets = [ds for ds in income_evo_datasets if any(abs(v) > 0.1 for v in ds['data'])]
    
    # Add One-Time Effects dataset (if any exist and are non-zero)
    if any(abs(v) > 0.1 for v in one_time_yearly):
        income_evo_datasets.append({
            'label': _eager('One-Time Effects'),
            'data': one_time_yearly,
            'backgroundColor': '#ffecb3', # Light amber
            'borderColor': '#ffc107',     # Solid amber
            'borderWidth': 1,
            'stack': 'income',
            'tooltipData': one_time_tooltips
        })
    
    expense_evo_datasets = []
    for idx, cat in enumerate(sorted(list(expense_categories))):
        cat_data = [float(yearly_buckets[y]['category_breakdown'].get(cat, 0)) for y in sorted_years]
        # Collect debug breakdown for this specific category across years
        cat_debug = [yearly_buckets[y]['debug_breakdown'].get(cat, {}) for y in sorted_years]
        
        color = category_color_map.get(cat, fallback_colors[idx % len(fallback_colors)])
        expense_evo_datasets.append({
            'label': cat,
            'data': cat_data,
            'debugData': cat_debug,
            'backgroundColor': color,
            'borderColor': '#000000',
            'borderWidth': 1.5,
            'pointBackgroundColor': color,
            'pointBorderColor': '#000000',
            'fill': True
        })
    
    # Filter out expense categories that are entirely zero
    expense_evo_datasets = [ds for ds in expense_evo_datasets if any(abs(v) > 0.1 for v in ds['data'])]

    # 2.2 Loan Evolution Chart
    loan_evo_datasets = []
    user_loans_list = list(user.loans.all())
    loan_colors = ['#dc3545', '#fd7e14', '#ffc107', '#20c997', '#0d6efd', '#6610f2', '#6f42c1', '#e83e8c']
    
    for idx, l in enumerate(user_loans_list):
        l_id_str = str(l.id)
        l_data = []
        l_events_yearly = []
        
        for y in sorted_years:
            l_data.append(float(yearly_buckets[y]['loan_balances'].get(l_id_str, 0)))
            # Filter events for this specific loan
            y_events = [e for e in yearly_buckets[y]['one_time_events'] if e.get('loan_name') == l.name]
            l_events_yearly.append(y_events)
            
        # Only add if there is any debt in the simulation period
        if any(v > 0 for v in l_data):
            loan_evo_datasets.append({
                'label': l.name,
                'data': l_data,
                'borderColor': loan_colors[idx % len(loan_colors)],
                'backgroundColor': loan_colors[idx % len(loan_colors)] + '1A', # 10% alpha
                'fill': False,
                'borderWidth': 3,
                'tension': 0.1,
                'tooltipData': l_events_yearly
            })

    # 3. Budget Pie & Current Month Data (Reference month breakdown)
    stichtag_val = simulation_params.get('stichtag')
    try:
        if isinstance(stichtag_val, str):
            target_date = datetime.datetime.strptime(stichtag_val, '%Y-%m-%d').date().replace(day=1)
        elif hasattr(stichtag_val, 'year'):
            target_date = stichtag_val.replace(day=1)
        else:
            target_date = timezone.now().date().replace(day=1)
    except:
        target_date = timezone.now().date().replace(day=1)

    # Find the forecast entry closest to target_date (avoids exact-match failures)
    current_month_data = min(forecast_data, key=lambda d: abs((d['date'] - target_date).days))
            
    budget_labels = list(current_month_data['category_breakdown'].keys())
    budget_data = list(current_month_data['category_breakdown'].values())
    budget_colors = [category_color_map.get(lbl, fallback_colors[i % len(fallback_colors)]) for i, lbl in enumerate(budget_labels)]

    # 5. Inflation Monitor (Real vs Nominal Gap + Lines)
    inflation_loss = []
    inflation_loss_percent = []
    for y in sorted_years:
        bucket = yearly_buckets[y]
        nom = float(bucket['nominal_net_worth'])
        real = float(bucket['real_net_worth'])
        loss = nom - real
        inflation_loss.append(loss)
        if nom > 0:
            percent = (loss / nom) * 100
        else:
            percent = 0.0
        inflation_loss_percent.append(percent)

    # Identify the index of the Stichtag's year for highlighting in charts
    stichtag_year = target_date.year
    stichtag_year_index = -1
    for i, yr in enumerate(sorted_years):
        if yr == stichtag_year:
            stichtag_year_index = i
            break

    inflation_data = {
        'labels': labels_yearly,
        'nominal': net_worth_nominal,
        'real': net_worth_real,
        'loss': inflation_loss,
        'loss_percent': inflation_loss_percent,
        'stichtag_index': stichtag_year_index
    }

    def get_first_data_index(labels, all_chart_datasets):
        """
        Finds the earliest index across multiple chart datasets where data starts.
        """
        if not labels:
            return 0
        
        first_idx = len(labels)
        for datasets in all_chart_datasets:
            for ds in datasets:
                data = ds.get('data', [])
                for i, val in enumerate(data):
                    if val is not None and val != 0:
                        if i < first_idx:
                            first_idx = i
                        break
        
        if first_idx == len(labels):
            return 0
        return first_idx

    def trim_chart_data(labels, datasets, stichtag_index=None, fixed_start_idx=None):
        """
        Trims leading zero-data periods using either a fixed index or auto-detection.
        """
        if not labels:
            return labels, datasets, stichtag_index

        if not datasets:
            idx = stichtag_index if stichtag_index is not None and 0 <= stichtag_index < len(labels) else 0
            return [labels[idx]], [], 0

        # If fixed_start_idx is provided, use it. Otherwise, auto-detect the first non-zero index.
        if fixed_start_idx is not None:
            first_idx = fixed_start_idx
        else:
            first_idx = len(labels)
            for ds in datasets:
                data = ds.get('data', [])
                for i, val in enumerate(data):
                    # Use a threshold to ignore rounding errors
                    if val is not None and abs(val) > 0.1:
                        if i < first_idx:
                            first_idx = i
                        break
        
        if first_idx >= len(labels):
            first_idx = 0
            
        # Trim labels and datasets
        trimmed_labels = labels[first_idx:]
        trimmed_datasets = []
        for ds in datasets:
            new_ds = ds.copy()
            # Automatically trim any list that has the same length as the original labels
            for key, value in ds.items():
                if isinstance(value, (list, tuple)) and len(value) == len(labels):
                    new_ds[key] = value[first_idx:]
            trimmed_datasets.append(new_ds)
            
        # Adjust stichtag_index
        new_stichtag_index = stichtag_index
        if stichtag_index is not None:
            new_stichtag_index = max(0, stichtag_index - first_idx)
                
        return trimmed_labels, trimmed_datasets, new_stichtag_index

    # Force language activation for chart data to ensure consistent translation
    with translation.override(translation.get_language()):
        # 1. Trim each chart individually for maximum compactness (no leading zeros)
        nw_series = [
            {'label': _('Net Worth (Nominal)'), 'data': net_worth_nominal, 'borderColor': '#0d6efd', 'fill': False, 'borderWidth': 4},
            {'label': _('Net Worth (Real)'), 'data': net_worth_real, 'borderColor': '#0d6efd', 'borderDash': [5, 5], 'fill': False, 'borderWidth': 2},
        ]
        if risk_scenario_active and baseline_yearly:
            nw_base = [float(baseline_yearly.get(y, {}).get('nominal_net_worth', 0)) for y in sorted_years]
            nw_real_base = [float(baseline_yearly.get(y, {}).get('real_net_worth', 0)) for y in sorted_years]
            nw_series.append({'label': _('Baseline ohne Stresstest (Nominal)'), 'data': nw_base, 'borderColor': '#6c757d', 'borderDash': [8, 4], 'fill': False, 'borderWidth': 2})
            nw_series.append({'label': _('Baseline ohne Stresstest (Real)'), 'data': nw_real_base, 'borderColor': '#adb5bd', 'borderDash': [4, 4], 'fill': False, 'borderWidth': 1.5})
        nw_labels, nw_datasets, nw_stichtag = trim_chart_data(labels_yearly, nw_series, stichtag_year_index)

        re_series = [
            {'label': _('Real Estate (Nominal)'), 'data': real_estate_yearly, 'borderColor': '#fd7e14', 'backgroundColor': 'rgba(253, 126, 20, 0.1)', 'fill': True},
            {'label': _('Real Estate (Real)'), 'data': real_estate_real_yearly, 'borderColor': '#fd7e14', 'borderDash': [5, 5], 'fill': False},
        ]
        if risk_scenario_active and baseline_yearly:
            re_base = [float(baseline_yearly.get(y, {}).get('real_estate_nominal', 0)) for y in sorted_years]
            re_series.append({'label': _('Immobilien Baseline (Nominal)'), 'data': re_base, 'borderColor': '#6c757d', 'borderDash': [8, 4], 'fill': False, 'borderWidth': 2})
        re_labels, re_datasets, re_stichtag = trim_chart_data(labels_yearly, re_series, stichtag_year_index)

        pa_labels, pa_datasets, pa_stichtag = trim_chart_data(labels_yearly, [
            {'label': _('Physical Assets (Nominal)'), 'data': physical_asset_yearly, 'borderColor': '#8a2be2', 'backgroundColor': 'rgba(138, 43, 226, 0.1)', 'fill': True},
            {'label': _('Physical Assets (Real)'), 'data': physical_asset_real_yearly, 'borderColor': '#8a2be2', 'borderDash': [5, 5], 'fill': False},
        ], stichtag_year_index)

        lp_series = [
            {'label': _('Liquid Assets (Nominal)'), 'data': liquid_assets_yearly, 'borderColor': '#198754', 'fill': False},
            {'label': _('Liquid Assets (Real)'), 'data': liquid_assets_real_yearly, 'borderColor': '#198754', 'borderDash': [5, 5], 'fill': False},
            {'label': _('Pension Capital (Nominal)'), 'data': pension_yearly, 'borderColor': '#6f42c1', 'fill': False},
            {'label': _('Pension Capital (Real)'), 'data': pension_real_yearly, 'borderColor': '#6f42c1', 'borderDash': [5, 5], 'fill': False},
        ]
        if risk_scenario_active and baseline_yearly:
            lp_base = [float(baseline_yearly.get(y, {}).get('liquid_nominal', 0)) for y in sorted_years]
            pen_base = [float(baseline_yearly.get(y, {}).get('pension_nominal', 0)) for y in sorted_years]
            lp_series.append({'label': _('Liquidität Baseline (Nominal)'), 'data': lp_base, 'borderColor': '#6c757d', 'borderDash': [8, 4], 'fill': False, 'borderWidth': 2})
            lp_series.append({'label': _('Vorsorge Baseline (Nominal)'), 'data': pen_base, 'borderColor': '#adb5bd', 'borderDash': [4, 4], 'fill': False, 'borderWidth': 1.5})
        lp_labels, lp_datasets, lp_stichtag = trim_chart_data(labels_yearly, lp_series, stichtag_year_index)

        # Cashflow Trend (Income vs Expenses)
        cf_series = [
            {'label': _('Income'), 'data': income_yearly, 'backgroundColor': 'rgba(25, 135, 84, 0.7)', 'order': 2, 
             'debugData': [yearly_buckets[y]['income_category_breakdown'] for y in sorted_years]},
            {'label': _('Expenses'), 'data': expenses_yearly, 'backgroundColor': 'rgba(220, 53, 69, 0.7)', 'order': 2,
             'debugData': [yearly_buckets[y]['category_breakdown'] for y in sorted_years]},
            {'label': _('Net Savings'), 'data': net_savings_yearly, 'type': 'line', 'borderColor': '#0d6efd', 'borderWidth': 2, 'fill': False, 'pointRadius': 3, 'order': 1},
        ]
        if risk_scenario_active and baseline_yearly:
            cf_base = [
                float(
                    baseline_yearly.get(y, {}).get('monthly_income', 0)
                    - baseline_yearly.get(y, {}).get('monthly_expenses', 0)
                    + baseline_yearly.get(y, {}).get('one_time_total', 0)
                )
                for y in sorted_years
            ]
            cf_series.append({'label': _('Sparquote Baseline'), 'data': cf_base, 'type': 'line', 'borderColor': '#6c757d', 'borderDash': [8, 4], 'borderWidth': 2, 'fill': False, 'pointRadius': 2, 'order': 0})
        cf_labels, cf_datasets, cf_stichtag = trim_chart_data(labels_yearly, cf_series, stichtag_year_index)

        ie_labels, ie_datasets, ie_stichtag = trim_chart_data(labels_yearly, income_evo_datasets, stichtag_year_index)
        ee_labels, ee_datasets, ee_stichtag = trim_chart_data(labels_yearly, expense_evo_datasets, stichtag_year_index)
        le_labels, le_datasets, le_stichtag = trim_chart_data(labels_yearly, loan_evo_datasets, stichtag_year_index)

        im_labels, im_datasets, im_stichtag = trim_chart_data(labels_yearly, [
            {'label': str(_('Nominal Value')), 'data': net_worth_nominal, 'borderColor': '#0d6efd', 'fill': False},
            {'label': str(_('Real Value (Purchasing Power)')), 'data': net_worth_real, 'borderColor': '#198754', 'fill': False},
            {
                'label': str(_('Purchasing Power Loss')), 
                'data': inflation_loss, 
                'backgroundColor': 'rgba(220, 53, 69, 0.5)', 
                'type': 'bar',
                'percentData': inflation_loss_percent
            }
        ], stichtag_year_index)

        chart_datasets = {
            'net_worth_chart': {
                'labels': nw_labels,
                'datasets': nw_datasets,
                'stichtag_index': nw_stichtag
            },
            'real_estate_forecast_chart': {
                'labels': re_labels,
                'datasets': re_datasets,
                'stichtag_index': re_stichtag
            },
            'physical_asset_forecast_chart': {
                'labels': pa_labels,
                'datasets': pa_datasets,
                'stichtag_index': pa_stichtag
            },
            'liquid_pension_forecast_chart': {
                'labels': lp_labels,
                'datasets': lp_datasets,
                'stichtag_index': lp_stichtag
            },
            'cashflow_chart': {
                 'labels': cf_labels,
                 'datasets': cf_datasets,
                 'stichtag_index': cf_stichtag
            },
            'income_evolution_chart': {
                'labels': ie_labels,
                'datasets': ie_datasets,
                'stichtag_index': ie_stichtag
            },
            'expense_evolution_chart': {
                'labels': ee_labels,
                'datasets': ee_datasets,
                'stichtag_index': ee_stichtag
            },
            'budget_pie_chart': {
                'labels': budget_labels,
                'datasets': [{'data': budget_data, 'backgroundColor': budget_colors}]
            },
            'loan_evolution_chart': {
                'labels': le_labels,
                'datasets': le_datasets,
                'stichtag_index': le_stichtag
            },
            'inflation_monitor_chart': {
                'labels': im_labels,
                'datasets': im_datasets,
                'stichtag_index': im_stichtag
            },
            'asset_allocation_chart': {
                'labels': [
                    _('Liquid Assets'),
                    _('Pension Capital'),
                    _('Accumulated Cash'),
                    _('Physical Assets'),
                    _('Real Estate'),
                ],
                'datasets': [{
                    'data': [
                        max(0.0, round(current_month_data.get('real_asset_total', 0), 2)),
                        max(0.0, round(current_month_data.get('real_pension_total', 0), 2)),
                        max(0.0, round(current_month_data.get('real_accumulated_cash', 0), 2)),
                        max(0.0, round(current_month_data.get('real_physical_asset_total', 0), 2)),
                        max(0.0, round(current_month_data.get('real_real_estate_total', 0), 2)),
                    ],
                    'backgroundColor': ['#0d6efd', '#6f42c1', '#198754', '#8a2be2', '#20c997'],
                    'hoverOffset': 8,
                }]
            },
            'upcoming_dates_widget': {
                'labels': [_eager('Date'), _eager('Categorisation'), _eager('Event'), _eager('Status')],
                'datasets': [] # We'll fill table_datasets instead
            }
        }

    # 6. Collect Important Dates/Deadlines
    upcoming_dates = []
    today = timezone.now().date()
    two_months_out = today + datetime.timedelta(days=60)
    
    # Loans
    for l in user.loans.all():
        if l.end_date and l.end_date >= today:
            upcoming_dates.append({
                'date': l.end_date, 'category': _('Loan'), 'name': f"{_('End of Loan')}: {l.name}",
                'status': 'urgent' if l.end_date <= two_months_out else 'info'
            })
        if l.interest_lock_end and l.interest_lock_end >= today:
            upcoming_dates.append({
                'date': l.interest_lock_end, 'category': _('Loan'), 'name': f"{_('End of Interest Lock')}: {l.name}",
                'status': 'warning' if l.interest_lock_end <= two_months_out else 'info'
            })
            
    # Pensions
    for p in user.pensions.all():
        if p.start_payout_date and p.start_payout_date >= today:
            upcoming_dates.append({
                'date': p.start_payout_date, 'category': _('Pension'), 'name': f"{_('Start of Payout')}: {p.provider}",
                'status': 'info'
            })
        if p.contribution_end_date and p.contribution_end_date >= today:
            upcoming_dates.append({
                'date': p.contribution_end_date, 'category': _('Pension'), 'name': f"{_('End of Contribution')}: {p.provider}",
                'status': 'info'
            })

    # Assets (Tagesgeld Hopping)
    for a in user.assets.all():
        if a.interest_teaser_until and a.interest_teaser_until >= today:
            upcoming_dates.append({
                'date': a.interest_teaser_until, 'category': _('Asset'), 'name': f"{_('Teaser Rate Expires')}: {a.name} ({a.interest_teaser_rate}%)",
                'status': 'danger' if a.interest_teaser_until <= today + datetime.timedelta(days=14) else ('warning' if a.interest_teaser_until <= two_months_out else 'info')
            })

    # Sales
    for pa in user.physical_assets.all():
        if pa.sale_date and pa.sale_date >= today:
            upcoming_dates.append({
                'date': pa.sale_date, 'category': _('Physical Asset'), 'name': f"{_('Planned Sale')}: {pa.name}",
                'status': 'info'
            })
            
    for re in user.real_estates.all():
        if re.sale_date and re.sale_date >= today:
            upcoming_dates.append({
                'date': re.sale_date, 'category': _('Real Estate'), 'name': f"{_('Planned Sale')}: {re.name}",
                'status': 'info'
            })

    # Cashflows
    for cf in user.cash_flows.filter(end_date__gte=today):
        upcoming_dates.append({
            'date': cf.end_date, 'category': _('Cash Flow'), 'name': f"{_('End of Cash Flow')}: {cf.name}",
            'status': 'warning' if cf.end_date <= two_months_out else 'info'
        })
        
    # Events
    for e in user.events.filter(date__gte=today):
        upcoming_dates.append({
            'date': e.date, 'category': _('Event'), 'name': e.name, 'status': 'info'
        })
        
    upcoming_dates.sort(key=lambda x: x['date'])
    # Only show next 10 or so
    upcoming_dates = upcoming_dates[:15]


    # Key Metrics for Summary Panels (Use REAL values for purchasing power consistency)
    last_month = forecast_data[-1]
    current_net_worth = round(current_month_data.get('real_net_worth', current_month_data.get('nominal_net_worth', 0)), 2)
    projected_net_worth = round(last_month.get('real_net_worth', last_month.get('nominal_net_worth', 0)), 2)
    current_monthly_income = round(current_month_data.get('monthly_income', 0), 2)
    current_monthly_expenses = round(current_month_data.get('monthly_expenses', 0), 2)
    current_pensions_total = round(current_month_data.get('real_pension_total', 0), 2)
    overdraft_adj = min(0.0, float(current_month_data.get('real_accumulated_cash', 0)))
    current_assets_total = round(current_month_data.get('real_asset_total', 0) + current_pensions_total + overdraft_adj, 2)
    current_physical_assets_total = round(current_month_data.get('real_physical_asset_total', 0), 2)
    current_real_estate_total = round(current_month_data.get('real_real_estate_total', 0), 2)
    current_debts_total = round(current_month_data.get('real_loan_total', 0), 2)
    current_total_combined = round(current_assets_total + current_physical_assets_total + current_real_estate_total - current_debts_total, 2)

    kpi_deltas = {}
    base_month_data = None
    if risk_scenario_active and baseline_forecast:
        base_month_data = min(baseline_forecast, key=lambda d: abs((d['date'] - target_date).days))
        base_last_month = baseline_forecast[-1]
        base_pensions = round(base_month_data.get('real_pension_total', 0), 2)
        base_overdraft = min(0.0, float(base_month_data.get('real_accumulated_cash', 0)))
        base_assets = round(base_month_data.get('real_asset_total', 0) + base_pensions + base_overdraft, 2)
        base_phys = round(base_month_data.get('real_physical_asset_total', 0), 2)
        base_re = round(base_month_data.get('real_real_estate_total', 0), 2)
        base_debts = round(base_month_data.get('real_loan_total', 0), 2)
        base_combined = round(base_assets + base_phys + base_re - base_debts, 2)
        base_end_real_nw = round(base_last_month.get('real_net_worth', 0), 2)
        base_end_nom_nw = round(base_last_month.get('nominal_net_worth', 0), 2)
        stress_end_nom_nw = round(last_month.get('nominal_net_worth', 0), 2)
        kpi_deltas = {
            'current_assets': round(current_assets_total - base_assets, 2),
            'monthly_income': round(current_monthly_income - round(base_month_data.get('monthly_income', 0), 2), 2),
            'monthly_expenses': round(current_monthly_expenses - round(base_month_data.get('monthly_expenses', 0), 2), 2),
            'total_pensions': round(current_pensions_total - base_pensions, 2),
            'current_pension_payout': round(current_month_data.get('monthly_pension_payout', 0) - base_month_data.get('monthly_pension_payout', 0), 2),
            'total_real_estate': round(current_real_estate_total - base_re, 2),
            'total_debts': round(current_debts_total - base_debts, 2),
            'total_combined_assets': round(current_total_combined - base_combined, 2),
            'end_net_worth_real_delta': round(projected_net_worth - base_end_real_nw, 2),
            'end_net_worth_nominal_delta': round(stress_end_nom_nw - base_end_nom_nw, 2),
        }
    
    # Calculate Total Expected Payout (Real value at Stichtag)
    raw_expected_sum = sum(p.expected_payout_at_retirement or 0 for p in user.pensions.all())
    
    # Calculate the adjustment growth factor from today to the Stichtag
    inflation_rate = Decimal(str(simulation_params.get('inflation_rate', profile.inflation_rate))) / 100
    stichtag_dt = simulation_params['stichtag']
    if isinstance(stichtag_dt, str):
        stichtag_dt = datetime.datetime.strptime(stichtag_dt, '%Y-%m-%d').date()
    
    today = timezone.now().date()
    
    # Calculate months from today to Stichtag for growth factor
    months_diff = (stichtag_dt.year - today.year) * 12 + (stichtag_dt.month - today.month)
    years_diff_decimal = Decimal(str(max(0, months_diff))) / 12
    growth_factor = (1 + inflation_rate) ** years_diff_decimal
    
    # Calculate adjustment factor for the target sum (if pensions not yet flowing)
    stichtag_dt = simulation_params['stichtag']
    if isinstance(stichtag_dt, str):
        stichtag_dt = datetime.datetime.strptime(stichtag_dt, '%Y-%m-%d').date()
    today = timezone.now().date()
    months_diff = (stichtag_dt.year - today.year) * 12 + (stichtag_dt.month - today.month)
    inflation_rate = Decimal(str(simulation_params.get('inflation_rate', profile.inflation_rate))) / 100
    inflation_factor = (1 + inflation_rate) ** (Decimal(str(max(0, months_diff))) / 12)
    
    simulated_nominal_payout = current_month_data.get('monthly_pension_payout', 0)
    
    # We strictly show the actual simulated cashflow at the Stichtag
    # (If not retired at Stichtag, it will correctly show 0)
    total_expected_pensions = simulated_nominal_payout
    
    simulated_end_age = int(profile.simulation_max_age)
    
    # 7. Table Gadget Data (Monthly Normalized)
    continuous_label = _('Continuous')
    # 7. Dynamic Table Widgets (Filtered by target_date)
    continuous_label = _('Continuous')
    # Helper for formatting validity periods
    def format_period(start_dt, end_dt):
        if start_dt and end_dt:
            return f"{start_dt.strftime('%m/%Y')} - {end_dt.strftime('%m/%Y')}"
        elif start_dt:
            return f"ab {start_dt.strftime('%m/%Y')}"
        elif end_dt:
            return f"bis {end_dt.strftime('%m/%Y')}"
        return continuous_label

    table_data_income = []
    month_cf_values = current_month_data.get('cash_flow_values', {})
    month_pension_payouts = current_month_data.get('pension_payout_values', {})
    month_debug = current_month_data.get('debug_breakdown', {})
    
    # 1. Manual Cash Flows (Income)
    for cf in user.cash_flows.select_related('category').filter(is_income=True):
        if (not cf.start_date or cf.start_date.replace(day=1) <= target_date) and \
           (not cf.end_date or cf.end_date.replace(day=1) >= target_date):
            sim_val = month_cf_values.get(str(cf.id))
            amt = sim_val if sim_val is not None else float(cf.exact_monthly_amount)
            if amt > 0:
                table_data_income.append({
                    'name': cf.name, 
                    'amount': float(amt), 
                    'category': cf.category.translated_name if cf.category else _('Income'),
                    'type': _('Manual'),
                    'year': format_period(cf.start_date, cf.end_date)
                })
    
    # 2. Asset withdrawals (Income, only if > 0)
    for a in user.assets.all():
        w_amt = float(a.withdrawal_amount or 0)
        if w_amt > 0 and a.withdrawal_start_date and a.withdrawal_start_date.replace(day=1) <= target_date:
            table_data_income.append({
                'name': f"{_('Withdrawal')}: {a.name}", 
                'amount': w_amt, 
                'category': _('Assets'),
                'type': _('Simulation'),
                'year': format_period(a.withdrawal_start_date, None)
            })

    table_data_current_pension_payout = []
    # 3. Pension payouts (Income, only if > 0, including disability/survivor pensions before retirement)
    for p in user.pensions.all():
        p_sim = month_pension_payouts.get(str(p.id))
        if p_sim is not None and p_sim > 0:
            p_amt = float(p_sim)
            table_data_income.append({
                'name': f"{_('Pension')}: {p.provider}", 
                'amount': p_amt, 
                'category': _('Pension'),
                'type': _('Contract'),
                'year': format_period(p.start_payout_date, None)
            })
            table_data_current_pension_payout.append({
                'name': p.provider,
                'amount': p_amt
            })
        elif p.start_payout_date and p.start_payout_date.replace(day=1) <= target_date:
            p_amt = float(p.expected_payout_at_retirement or p.gross_payout or 0)
            if p_amt > 0:
                table_data_income.append({
                    'name': f"{_('Pension')}: {p.provider}", 
                    'amount': float(p_amt), 
                    'category': _('Pension'),
                    'type': _('Contract'),
                    'year': format_period(p.start_payout_date, None)
                })
                table_data_current_pension_payout.append({
                    'name': p.provider,
                    'amount': float(p_amt)
                })

    # 3b. Crisis Income (ALG I / Private BU Payout)
    for cat_key in (str(_('Sozialleistungen & Transfers')), str(_('Versicherungsleistung'))):
        for item_label, item_val in month_debug.get(cat_key, {}).items():
            if item_val and float(item_val) > 0:
                table_data_income.append({
                    'name': item_label,
                    'amount': float(item_val),
                    'category': cat_key,
                    'type': _('Simulation'),
                    'year': continuous_label
                })

    # 4. One-Time Income Events occurring at target_date month
    for e in user.events.all():
        if e.value and e.value > 0 and e.date and e.date.year == target_date.year and e.date.month == target_date.month:
            table_data_income.append({
                'name': f"{_('Event')}: {e.name}",
                'amount': float(e.value),
                'category': _('One-Time'),
                'type': _('Event'),
                'year': e.date.strftime('%d.%m.%Y')
            })

    # 5. Real Estate rental income
    for re in user.real_estates.all():
        rent = float(re.rental_income_monthly or 0)
        if rent > 0:
            is_owned = True
            if re.acquisition_date and re.acquisition_date.replace(day=1) > target_date:
                is_owned = False
            if re.sale_date and re.sale_date.replace(day=1) <= target_date:
                is_owned = False
            if re.is_sold and target_date >= (re.sale_date or today).replace(day=1):
                is_owned = False
            if is_owned:
                table_data_income.append({
                    'name': f"{_('Mieteinnahme')}: {re.name}",
                    'amount': rent,
                    'category': _('Real Estate'),
                    'type': _('Contract'),
                    'year': format_period(re.acquisition_date, re.sale_date)
                })

    table_data_expense = []
    # 1. Manual Cash Flows
    for cf in user.cash_flows.select_related('category').filter(is_income=False):
        if (not cf.start_date or cf.start_date.replace(day=1) <= target_date) and \
           (not cf.end_date or cf.end_date.replace(day=1) >= target_date):
            sim_val = month_cf_values.get(str(cf.id))
            amt = sim_val if sim_val is not None else float(cf.exact_monthly_amount)
            if amt > 0:
                table_data_expense.append({
                    'name': cf.name, 
                    'amount': float(amt), 
                    'category': cf.category.translated_name if cf.category else _('Expense'),
                    'type': _('Manual'),
                    'year': str(cf.start_date.year) if cf.start_date else continuous_label
                })

    # 2. Pension contributions (Expense, using actual simulated breakdown so paused contributions are hidden)
    sparen_debug = month_debug.get("Sparen", {})
    for p in user.pensions.all():
        if p.monthly_contribution and p.monthly_contribution > 0:
            if not p.contribution_end_date or p.contribution_end_date.replace(day=1) > target_date:
                p_contrib_sim = sparen_debug.get(f"Pension: {p.provider}")
                if p_contrib_sim is not None and float(p_contrib_sim) > 0:
                    table_data_expense.append({
                        'name': f"{_('Contribution')}: {p.provider}", 
                        'amount': float(p_contrib_sim), 
                        'category': _('Savings'),
                        'type': _('Contract'),
                        'year': str(p.contribution_end_date.year) if p.contribution_end_date else continuous_label
                    })

    # 2b. Crisis Expense (BU Pflege- & Therapiemehrbedarf)
    bu_extra = month_debug.get("Gesundheit", {}).get(str(_('BU Pflege- & Therapiemehrbedarf')))
    if bu_extra and float(bu_extra) > 0:
        table_data_expense.append({
            'name': str(_('BU Pflege- & Therapiemehrbedarf')),
            'amount': float(bu_extra),
            'category': _('Gesundheit'),
            'type': _('Simulation'),
            'year': continuous_label
        })

    # 3. Loan installments (Expense, using actual simulated installment so interest shock is shown)
    kredit_debug = month_debug.get("Kredit", {})
    for l in user.loans.all():
        if (not l.end_date or l.end_date.replace(day=1) >= target_date) and (l.start_date.replace(day=1) <= target_date):
            l_sim_inst = kredit_debug.get(f"Loan: {l.name}", float(l.monthly_installment))
            if float(l_sim_inst) > 0:
                table_data_expense.append({
                    'name': f"{_('Loan Installment')}: {l.name}", 
                    'amount': float(l_sim_inst), 
                    'category': _('Loan'),
                    'type': _('Contract'),
                    'year': str(l.end_date.year) if l.end_date else continuous_label
                })

    # 4. Physical Asset storage costs (Expense)
    for pa in user.physical_assets.all():
        if pa.storage_costs_monthly and pa.storage_costs_monthly > 0:
            is_owned = True
            if pa.acquisition_date and pa.acquisition_date.replace(day=1) > target_date:
                is_owned = False
            if pa.sale_date and pa.sale_date.replace(day=1) <= target_date:
                is_owned = False
            if pa.is_sold and target_date >= (pa.sale_date or today).replace(day=1):
                is_owned = False
            
            if is_owned:
                table_data_expense.append({
                    'name': f"{_('Storage')}: {pa.name}", 
                    'amount': float(pa.storage_costs_monthly), 
                    'category': _('Physical Assets'),
                    'type': _('Manual'),
                    'year': str(pa.sale_date.year) if pa.sale_date else continuous_label
                })

    # 5. Real Estate maintenance and ancillary costs (Expense)
    for re in user.real_estates.all():
        costs = (re.maintenance_costs_monthly or 0) + (re.ancillary_costs_monthly or 0)
        if costs > 0:
            is_owned = True
            if re.acquisition_date and re.acquisition_date.replace(day=1) > target_date:
                is_owned = False
            if re.sale_date and re.sale_date.replace(day=1) <= target_date:
                is_owned = False
            if re.is_sold and target_date >= (re.sale_date or today).replace(day=1):
                is_owned = False

            if is_owned:
                table_data_expense.append({
                    'name': f"{_('Maintenance/Costs')}: {re.name}", 
                    'amount': float(costs), 
                    'category': _('Real Estate'),
                    'type': _('Manual'),
                    'year': str(re.sale_date.year) if re.sale_date else continuous_label
                })

    # 6. Unlinked active Insurance Policies (Expense)
    for ins in user.insurances.filter(is_active=True, include_in_cashflow=True, linked_cash_flow__isnull=True):
        if (not ins.start_date or ins.start_date.replace(day=1) <= target_date) and \
           (not ins.end_date or ins.end_date.replace(day=1) >= target_date):
            prem = float(ins.monthly_premium_amount or 0)
            if prem > 0:
                table_data_expense.append({
                    'name': f"{_('Insurance')}: {ins.name}",
                    'amount': prem,
                    'category': _('Versicherungen und Bank'),
                    'type': _('Contract'),
                    'year': str(ins.end_date.year) if ins.end_date else continuous_label
                })

    asset_balances_stichtag = current_month_data.get('asset_balances', {})
    pension_balances_stichtag = current_month_data.get('pension_balances', {})
    table_data_asset = []
    for a in user.assets.all():
        rate_display = f"{a.growth_rate or 0}%"
        teaser_active = False
        if a.interest_teaser_rate is not None and a.interest_teaser_until and today <= a.interest_teaser_until:
            rate_display = f"{a.interest_teaser_rate}% -> {a.growth_rate or 0}%"
            teaser_active = True
            
        a_bal = asset_balances_stichtag.get(str(a.id), float(a.value or 0))
        table_data_asset.append({
            'name': a.name, 
            'amount': float(a_bal), 
            'category': _('Asset'),
            'rate': rate_display,
            'year': continuous_label,
            'teaser_until': a.interest_teaser_until.strftime('%d.%m.%Y') if a.interest_teaser_until else None,
            'teaser_active': teaser_active
        })


    for p in user.pensions.all():
        if p.pension_type == 'statutory':
            continue
        p_bal = pension_balances_stichtag.get(str(p.id), float(p.current_value or 0))
        table_data_asset.append({
            'name': f"{_('Pension')}: {p.provider}", 
            'amount': float(p_bal), 
            'category': _('Pension'),
            'rate': f"{p.growth_rate or 0}%",
            'year': continuous_label
        })

    pension_balances_stichtag = current_month_data.get('pension_balances', {})
    table_data_pension = []
    for p in user.pensions.all():
        year = str(p.start_payout_date.year) if p.start_payout_date else continuous_label
        payout_val = float(p.expected_payout_at_retirement if p.expected_payout_at_retirement is not None else (p.gross_payout or 0))
        p_cap = float(pension_balances_stichtag.get(str(p.id), p.current_value or 0))
        table_data_pension.append({
            'id': p.id,
            'name': p.provider, 
            'amount': payout_val, 
            'capital_balance': p_cap,
            'pension_type': p.pension_type,
            'pension_points': float(p.pension_points) if p.pension_points else 0,
            'gross_payout': float(p.gross_payout) if p.gross_payout else 0,
            'expected_payout': float(p.expected_payout_at_retirement) if p.expected_payout_at_retirement else 0,
            'category': _('Pension'),
            'contribution': float(p.monthly_contribution or 0),
            'year': year
        })

    table_data_event = []
    for e in user.events.all():
        table_data_event.append({
            'name': e.name, 
            'amount': float(e.value), 
            'category': _('One-Time'),
            'date': e.date.strftime('%d.%m.%Y'),
            'year': str(e.date.year)
        })

    table_data_loan = []
    loan_interest_map = getattr(engine, 'loan_interest_totals', {})

    for l in user.loans.all():
        l_id_str = str(l.id)
        # Remaining balance at Stichtag
        current_bal = current_month_data.get('loan_balances', {}).get(l_id_str, 0.0)
        total_int = loan_interest_map.get(l_id_str, 0.0)

        table_data_loan.append({
            'name': l.name,
            'type_display': str(l._meta.verbose_name),
            'amount': float(l.nominal_amount), 
            'current_balance': float(current_bal),
            'total_interest': float(total_int),
            'provider': l.provider,
            'interest_rate': float(l.interest_rate),
            'monthly_payment': float(l.monthly_installment),
            'year': str(l.end_date.year) if l.end_date else continuous_label
        })

    table_data_upcoming_dates = []
    for d in upcoming_dates:
        table_data_upcoming_dates.append({
            'date': d['date'].strftime('%d.%m.%Y'),
            'category': str(d['category']),
            'name': d['name'],
            'status': d['status']
        })

    table_datasets = {
        'income_table_widget': table_data_income,
        'expense_table_widget': table_data_expense,
        'asset_table_widget': table_data_asset,
        'pension_table_widget': table_data_pension,
        'current_pension_payout_widget': table_data_current_pension_payout,
        'event_table_widget': table_data_event,
        'loan_table_widget': table_data_loan,
        'upcoming_dates_widget': table_data_upcoming_dates,
    }
    table_json = {k: json.dumps(v, cls=DjangoJSONEncoder) for k, v in table_datasets.items()}


    # Key Metrics for Summary Panels

    # Ensure all chart titles and descriptions are eagerly translated in the current language context
    with translation.override(translation.get_language()):
        translated_available_charts = {
            k: {**v, 'title': _(str(v['title'])), 'description': _(str(v.get('description', '')))} 
            for k, v in AVAILABLE_CHARTS.items()
        }
        translated_summary_widgets = {
            k: {**v, 'title': _(str(v['title'])), 'description': _(str(v.get('description', '')))} 
            for k, v in SUMMARY_WIDGETS.items()
        }

        # --- Pre-attach titles and descriptions for easy template access ---
        for item in layout:
            info = translated_available_charts.get(item['id'], {})
            item['display_title'] = info.get('title', item['id'])
            item['help_text'] = info.get('description', '')
            
        from .services_kpi import resolve_dashboard_subpage_kpis, enrich_dashboard_kpi_items
        visible_subpage_ids = [item['id'] for item in summary_layout if item.get('visible')]
        subpage_kpis = resolve_dashboard_subpage_kpis(
            user,
            visible_subpage_ids,
            target_date=target_date,
            forecast_point=current_month_data,
            baseline_point=base_month_data,
        )

        for item in summary_layout:
            info = translated_summary_widgets.get(item['id'], {})
            item['display_title'] = info.get('title', item['id'])
            item['help_text'] = info.get('description', '')
            item['subpage_kpi'] = subpage_kpis.get(item['id'])

        enrich_dashboard_kpi_items(
            summary_layout,
            user=user,
            profile=profile,
            forecast_data=forecast_data,
            summary_widgets=translated_summary_widgets,
            current_metrics={
                'monthly_income': current_monthly_income,
                'monthly_expenses': current_monthly_expenses,
                'expected_payout': raw_expected_sum,
                'current_pension_payout': total_expected_pensions,
            },
        )

    context = {
        'profile': profile,
        'currency': profile.currency or 'EUR',
        'layout': layout,
        'summary_layout': summary_layout,
        'layout_json': json.dumps(layout, cls=DjangoJSONEncoder),
        'summary_layout_json': json.dumps(summary_layout, cls=DjangoJSONEncoder),
        'available_charts': translated_available_charts,
        'summary_widgets': translated_summary_widgets,
        'chart_datasets': chart_datasets,
        'simulation_params': simulation_params,
        'profile_params': profile_params,
        'is_simulation_active': is_simulation_active,
        'risk_scenario_active': risk_scenario_active,
        'risk_scenario_summary': getattr(engine, 'risk_metrics', {}),
        'kpi_deltas': kpi_deltas,
        'affected_charts': affected_charts,
        'current_net_worth': current_net_worth,
        'projected_net_worth': projected_net_worth,
        'simulated_end_age': simulated_end_age,
        'current_assets_total': current_assets_total,
        'current_monthly_income': current_monthly_income,
        'current_monthly_expenses': current_monthly_expenses,
        'current_pensions_total': current_pensions_total,
        'current_physical_assets_total': current_physical_assets_total,
        'current_real_estate_total': current_real_estate_total,
        'current_debts_total': current_debts_total,
        'current_total_combined': current_total_combined,
        'has_hidden_components': any(not item.get('visible', True) for item in layout) or any(not item.get('visible', True) for item in summary_layout),
        'total_expected_pensions': raw_expected_sum, # The raw target sum from contracts
        'simulated_pension_payout': total_expected_pensions, # The actual simulated payout at Stichtag
        'stichtag_year_index': stichtag_year_index,
        'simulation_config': simulation_config,
        'table_config': table_config,
        'table_datasets': table_datasets,
        'debug_lang': translation.get_language(),
        'debug_trans_test': translation.gettext('Help'),
    }
    
    if request.headers.get('HX-Request'):
        from django.template.loader import render_to_string
        charts_html = render_to_string('finance/partials/dashboard_charts.html', context, request=request)
        summary_html = render_to_string('finance/partials/dashboard_summary.html', context, request=request)
        return HttpResponse(charts_html + summary_html)
        
    return render(request, 'finance/dashboard.html', context)


def _async_import_task(batch_id, file_path, filename):
    """
    Background worker that performs the long-running AI categorization.
    """
    from django.db import connections
    from .models import ImportBatch
    from .import_services import ExcelParserService
    import logging
    
    logger = logging.getLogger(__name__)

    try:
        # Re-fetch the batch to ensure we have the latest state
        batch = ImportBatch.objects.get(id=batch_id)
        user = batch.user
        service = ExcelParserService(user, file_path, filename)
        service.parse_and_categorize(batch=batch)

        # Mark as 100% only AFTER everything is done and saved
        cache_key_progress = f"import_progress_{batch.user.id}"
        cache.set(cache_key_progress, 100, 300) # 5 minutes timeout
    except Exception as e:
        import traceback
        error_trace = traceback.format_exc()
        error_detailed = f"Kritischer Fehler: {str(e)}\n\nDetails:\n{error_trace}"
        logger.error(error_detailed)
        try:
            batch = ImportBatch.objects.get(id=batch_id)
            batch.ai_log = error_detailed
            batch.save()
            
            # Save the error to cache so the UI shows the TRACEBACK
            cache_key_progress = f"import_progress_{batch.user.id}"
            cache_key_error = f"import_error_{batch.user.id}"
            cache.set(cache_key_progress, -1, 300)
            cache.set(cache_key_error, error_detailed, 300)
        except:
            pass
    finally:
        for conn in connections.all():
            conn.close()

@login_required
def upload_bank_transactions(request):
    if request.method == 'POST':
        # 0. Cleanup old unapplied batches - gracefully
        try:
            cutoff = timezone.now() - datetime.timedelta(hours=24)
            # Only cleanup batches that are neither applied nor very recent
            ImportBatch.objects.filter(user=request.user, is_applied=False, date__lt=cutoff).delete()
        except Exception as e:
            import logging
            logger = logging.getLogger(__name__)
            logger.warning(f"Cleanup of old batches failed: {e}")

        form = BankImportForm(request.POST, request.FILES)
        if form.is_valid():
            uploaded_file = request.FILES['file']
            
            # 1. Create the Batch synchronously so we have an ID
            batch = ImportBatch.objects.create(
                user=request.user, 
                filename=uploaded_file.name
            )

            # 2. Save file for the thread
            temp_subdir = os.path.join(settings.MEDIA_ROOT, 'temp_imports')
            os.makedirs(temp_subdir, exist_ok=True)
            file_path = os.path.join(temp_subdir, f"batch_{batch.id}_{int(time.time())}.xlsx")
            
            with open(file_path, 'wb+') as destination:
                for chunk in uploaded_file.chunks():
                    destination.write(chunk)

            # 3. Reset progress and CLEAR previous errors
            cache_key_progress = f"import_progress_{request.user.id}"
            cache_key_error = f"import_error_{request.user.id}"
            cache.set(cache_key_progress, 0, 300)
            cache.delete(cache_key_error)

            # 4. Start background thread
            thread = threading.Thread(target=_async_import_task, args=(batch.id, file_path, uploaded_file.name))
            thread.daemon = True
            thread.start()

            return redirect('finance:import_processing')
    else:
        form = BankImportForm()
    
    ai_active = bool(settings.GEMINI_API_KEY) or bool(getattr(settings, 'GROQ_API_KEY', None))
    batches = ImportBatch.objects.filter(user=request.user).order_by('-date')
    
    return render(request, 'finance/import_upload.html', {
        'form': form,
        'ai_active': ai_active,
        'batches': batches
    })

@login_required
def import_processing(request):
    # Find the latest unapplied batch
    latest_batch = ImportBatch.objects.filter(user=request.user, is_applied=False).order_by('-date').first()
    
    cache_key_progress = f"import_progress_{request.user.id}"
    cache_key_error = f"import_error_{request.user.id}"
    
    progress = cache.get(cache_key_progress, 0)
    error_msg = cache.get(cache_key_error, None)
    
    # We no longer redirect immediately on 100% here, the template will handle it
    # to show the button and message!
    
    return render(request, 'finance/import_processing.html', {
        'progress': progress,
        'error_msg': error_msg,
        'batch': latest_batch
    })

def _ensure_category_filters(user):
    """
    Robust synchronization: Ensures each category has exactly one ImportFilter.
    Prevents duplicates and re-links filters orphaned by category deletion.
    Atomic approach with IntegrityError handling to support multi-instance environments.
    """
    from django.db import IntegrityError
    all_categories = Category.objects.all()
    for cat in all_categories:
        # 1. Fast check: is it already correctly linked?
        if ImportFilter.objects.filter(user=user, category=cat).exists():
            continue
            
        # 2. Try to re-link an orphaned filter (category=NULL) with same name
        orphaned = ImportFilter.objects.filter(
            user=user, 
            category__isnull=True, 
            target_name=cat.name
        ).first()
        
        if orphaned:
            orphaned.category = cat
            orphaned.save()
        else:
            # 3. Double-check again right before creation to prevent race conditions
            if not ImportFilter.objects.filter(user=user, category=cat).exists():
                # 4. Create a fresh filter
                ImportFilter.objects.create(
                    user=user,
                    category=cat,
                    target_name=cat.name,
                    search_query='', # Field will be filled during review
                    is_active=True
                )

@login_required
def review_bank_transactions(request, batch_id):
    # Force resolution of the lazy request.user object to prevent 'CustomUser' object has no attribute 'user'
    user = request.user._wrapped if hasattr(request.user, '_wrapped') else request.user
    if not user.is_authenticated:
        from django.shortcuts import redirect
        return redirect('login')
    
    profile = user.profile
    _ensure_category_filters(user)
    
    batch = get_object_or_404(ImportBatch, id=batch_id, user=request.user)
    
    # 1. Search Query for Mapping Pane
    q = request.GET.get('q', '').strip()
    
    # 2. Split into panes
    # Mapping: Not ignored, NO category
    mapping_qs = batch.transactions.select_related('category').filter(is_ignored=False, category__isnull=True)
    if q:
        mapping_qs = mapping_qs.filter(description__icontains=q)
    
    mapping_list = mapping_qs.order_by('date')
    
    # Ready: Not ignored, HAS category
    ready_list = batch.transactions.select_related('category', 'existing_source').filter(is_ignored=False, category__isnull=False).order_by('date', '-amount')
    
    # Total sum for Ready Pane
    total_ready = sum(t.amount for t in ready_list)
    
    categories = Category.objects.all()
    filters = ImportFilter.objects.filter(user=request.user).order_by('target_name')
    
    # Check if this is an HTMX request for specific panes
    if request.headers.get('HX-Request'):
        target = request.GET.get('target', '')
        if 'mapping-search' in target:
            return render(request, 'finance/partials/import_mapping_pane.html', {
                'transactions': mapping_list,
                'categories': categories,
                'batch': batch,
                'q': q,
                'profile': profile
            })
        elif 'ready-pane' in target:
            return render(request, 'finance/partials/import_ready_pane.html', {
                'ready_list': ready_list,
                'total_ready': total_ready,
                'profile': profile,
                'conflict_count': ready_list.filter(has_conflict=True, is_confirmed=False).count(),
                'batch': batch
            })

    return render(request, 'finance/import_review.html', {
        'batch': batch,
        'mapping_list': mapping_list,
        'ready_list': ready_list,
        'total_ready': total_ready,
        'categories': categories,
        'filters': filters,
        'q': q,
        'profile': profile,
        'ai_active': bool(settings.GEMINI_API_KEY or settings.GROQ_API_KEY),
        'conflict_count': ready_list.filter(has_conflict=True, is_confirmed=False).count()
    })

@login_required
def confirm_bank_transaction(request, transaction_id):
    """
    HTMX endpoint to toggle fields.
    Now supports moving rows between Mapping and Ready panes.
    """
    transaction = get_object_or_404(PendingTransaction, id=transaction_id, batch__user=request.user)
    
    field = request.GET.get('field')
    value = request.GET.get('value')
    
    was_mapping = (transaction.category is None and not transaction.is_ignored)
    was_ready = (transaction.category is not None and not transaction.is_ignored)
    was_ignored = transaction.is_ignored
    
    if field == 'is_ignored':
        transaction.is_ignored = (value == 'true')
    elif field == 'is_recurring':
        transaction.is_recurring = (value == 'true')
    elif field == 'is_income':
        transaction.is_income = (value == 'true')
    elif field == 'category':
        from .llm import clean_description
        from .models import CategorizationMemory
        
        if value:
            cat = Category.objects.get(id=value)
            transaction.category = cat
            transaction.is_ready = True
            transaction.is_ignored = False
            
            # LEARNING: Save to categorization memory
            cleaned = clean_description(transaction.description)
            CategorizationMemory.objects.update_or_create(
                user=request.user, 
                description=cleaned,
                defaults={'category': cat}
            )
        else:
            transaction.category = None
            transaction.is_ready = False
            transaction.is_ignored = False
    elif field == 'frequency':
        transaction.frequency = value
    elif field == 'is_confirmed':
        transaction.is_confirmed = (value == 'true')
    transaction.save()
    
    is_mapping = (transaction.category is None and not transaction.is_ignored)
    is_ready = (transaction.category is not None and not transaction.is_ignored)
    is_ignored = transaction.is_ignored
    
    categories = Category.objects.all()
    batch = transaction.batch
    
    # Recalculate states for OOB updates
    mapping_count = batch.transactions.filter(is_ignored=False, category__isnull=True).count()
    ready_count = batch.transactions.filter(is_ignored=False, category__isnull=False).count()
    total_ready = sum(t.amount for t in batch.transactions.filter(is_ignored=False, category__isnull=False))
    
    from django.contrib.humanize.templatetags.humanize import intcomma
    total_str = f"{intcomma(round(total_ready, 2))}"
    
    # Build OOB Components
    oob_elements = []
    
    # 1. Total Sum update
    oob_elements.append(f'<span id="total-ready-sum" hx-swap-oob="innerHTML">{total_str}</span>')
    
    # 2. Empty Message Toggles
    if mapping_count == 0:
        # Show empty mapping message if not present
        empty_mapping_html = render_to_string('finance/partials/import_mapping_pane.html', {'transactions': [], 'batch': batch})
        # Extract only the empty message row part if possible, or just re-render the whole tbody
        oob_elements.append(f'<tbody id="mapping-rows" hx-swap-oob="innerHTML">{render_to_string("finance/partials/import_row_empty_msg.html") if "import_row_empty_msg.html" in locals() else "<tr><td colspan=\"6\" class=\"text-center py-5\"><h5 class=\"text-success\">Alle Posten zugeordnet!</h5></td></tr>"}</tbody>')
    elif was_mapping and mapping_count == 1:
        # If it was empty before (not really possible if we just moved one OUT, but if we moved one IN)
        pass 

    # 3. Handle Pane Transitions
    main_response = ""
    
    if was_mapping:
        if is_ready:
            # Move Mapping -> Ready
            main_response = "" # Deletes the row via hx-swap="delete" in template
            
            # OOB: Render ready row with built-in OOB logic
            oob_elements.append(render_to_string('finance/partials/import_ready_row.html', {
                't': transaction, 
                'categories': categories,
                'hx_oob': True
            }).strip())
            
            # OOB: Re-render total sum
            total_ready = sum(t.amount for t in PendingTransaction.objects.filter(batch=batch, is_ready=True, is_ignored=False))
            total_str = format_html('{}', number_format(total_ready, 2))
            oob_elements.append(f'<span id="total-ready-sum" hx-swap-oob="innerHTML">{total_str}</span>')

            # OOB: Empty Mapping Message
            if mapping_count == 0:
                msg = _("All items assigned!")
                oob_elements.append(f'<tr id="empty-mapping-msg" hx-swap-oob="afterbegin:#mapping-rows"><td colspan="6" class="text-center py-5 text-success fw-bold"><i class="bi bi-check-circle me-2"></i>{msg}</td></tr>')
            
            # OOB: Hide Empty Ready Message
            oob_elements.append('<tr id="empty-ready-msg" hx-swap-oob="delete"></tr>')
        elif is_ignored:
            # Move Mapping -> Ignored
            main_response = ""
        else:
            # Stay in Mapping (e.g. type toggle)
            main_response = render_to_string('finance/partials/import_row.html', {'t': transaction, 'categories': categories})
            
    elif was_ready:
        if is_mapping:
            # Move Ready -> Mapping
            main_response = "" # Deletes the row via hx-swap="delete" in template
            
            # OOB: Render mapping row with built-in OOB logic
            oob_elements.append(render_to_string('finance/partials/import_row.html', {
                't': transaction, 
                'categories': categories,
                'hx_oob': True
            }).strip())
            
            # OOB: Empty Ready Message
            if ready_count == 0:
                msg = _("No transactions ready yet.")
                oob_elements.append(f'<tr id="empty-ready-msg" hx-swap-oob="afterbegin:#ready-rows"><td colspan="7" class="text-center py-5 text-muted"><i class="bi bi-info-circle me-2"></i>{msg}</td></tr>')
            
            # OOB: Hide Empty Mapping Message
            oob_elements.append('<tr id="empty-mapping-msg" hx-swap-oob="delete"></tr>')
        elif is_ignored:
            # Move Ready -> Ignored
            main_response = ""
        else:
            # Stay in Ready (e.g. confirmation toggle)
            main_response = render_to_string('finance/partials/import_ready_row.html', {'t': transaction, 'categories': categories}).strip()

    # Final construction: No more manual OOB buildup, just trigger a global refresh
    response = HttpResponse(main_response)
    response['HX-Trigger'] = 'import-updated'
    return response

@login_required
def apply_import_batch(request, batch_id):
    batch = get_object_or_404(ImportBatch, id=batch_id, user=request.user)
    if batch.is_applied:
        messages.warning(request, _("This import has already been applied."))
        return redirect('finance:dashboard')
        
    # Only import transactions that have a category assigned (Ready pane)
    transactions = batch.transactions.filter(is_ignored=False, category__isnull=False)
    total_unassigned = batch.transactions.filter(is_ignored=False, category__isnull=True).count()
    
    # 1. Automatic Historical Alignment: 
    # For each category being imported, set end_date for previous years if still open.
    applied_categories = transactions.values_list('category', flat=True).distinct()
    import datetime
    
    for cat_id in applied_categories:
        # For each year in the current import
        import_years = transactions.filter(category_id=cat_id).values_list('date__year', flat=True).distinct()
        for yr in import_years:
            # Find the MOST RECENT entry for this category that was before this year and is still "open"
            old_entry = CashFlowSource.objects.filter(
                user=request.user,
                category_id=cat_id,
                start_date__year__lt=yr,
                end_date__isnull=True
            ).order_by('-start_date').first()
            
            if old_entry:
                # Set end_date to end of previous year
                old_entry.end_date = datetime.date(yr - 1, 12, 31)
                old_entry.save(update_fields=['end_date'])

    # 2. Process Transactions (NOW AGGREGATED per YEAR and CATEGORY)
    count_one_time = 0
    count_recurring = 0
    
    # We group rows by (Category, Year) to create or update yearly plan entries
    # The PendingTransactions already represent the years
    for t in transactions:
            # Check for same-year update (Conflict)
            if t.has_conflict:
                if not t.is_confirmed:
                    # Skip if conflict exists but user hasn't explicitly clicked "Overwrite"
                    continue
                
                # Overwrite existing source
                source = t.existing_source
                if source:
                    source.value = abs(t.amount)
                    source.name = t.description
                    source.is_income = t.is_income
                    source.notes = t.matched_terms
                    source.save()
                    count_recurring += 1
            else:
                # Create NEW yearly entry
                CashFlowSource.objects.create(
                    user=request.user,
                    name=t.description,
                    value=abs(t.amount),
                    is_income=t.is_income,
                    start_date=datetime.date(t.date.year, 1, 1),
                    category=t.category,
                    frequency='yearly',
                    is_inflation_adjusted=False,
                    notes=t.matched_terms
                )
                count_recurring += 1
            
    # 3. Persistent Memory: Remember which rows were handled (assigned or ignored)
    processed_transactions = batch.transactions.filter(
        models.Q(category__isnull=False) | models.Q(is_ignored=True)
    )
    for trans in processed_transactions:
        if trans.raw_signatures:
            sigs = [s for s in trans.raw_signatures.split(';') if s]
            hash_objs = [
                ProcessedTransactionHash(user=request.user, hash=sig, batch=batch)
                for sig in sigs
            ]
            ProcessedTransactionHash.objects.bulk_create(hash_objs, ignore_conflicts=True)

    # Mark as applied
    batch.is_applied = True
    batch.save(update_fields=['is_applied'])
    
    msg = _(f"Import successful: {count_recurring} plan entries created/updated.")
    if total_unassigned > 0:
        msg += " " + _(f"{total_unassigned} unassigned items were discarded.")
    
    messages.success(request, msg)
    return redirect('finance:dashboard')

@login_required
def get_import_progress(request):
    """
    Returns the current import progress percentage AND the ai_log as HTML.
    Target for HTMX polling.
    """
    cache_key = f"import_progress_{request.user.id}"
    progress = cache.get(cache_key, 0)
    
    # Fetch the latest batch to get the REAL-TIME log
    latest_batch = ImportBatch.objects.filter(user=request.user, is_applied=False).order_by('-date').first()
    log_content = latest_batch.ai_log if latest_batch else _eager("Waiting for batch...")
    
    # Status and styling logic
    is_finished = (progress >= 100)
    is_error = (progress == -1)
    
    color_class = "bg-primary"
    if is_finished: color_class = "bg-success"
    if is_error: color_class = "bg-danger"
    
    progress_val = 100 if is_finished else (0 if is_error else progress)
    
    # Building the HTML fragment
    # IMPORTANT: We only include hx-get if NOT finished/error to STOP polling
    polling_attrs = ""
    if not (is_finished or is_error):
        polling_attrs = f'hx-get="{reverse("finance:import_progress")}" hx-trigger="every 1.5s" hx-swap="outerHTML"'

    # We include a 'Cancel' button while the process is NOT finished or error.
    cancel_html = ""
    if not (is_finished or is_error) and latest_batch:
        cancel_url = reverse('finance:delete_import_batch', args=[latest_batch.id])
        cancel_html = f'''
        <div class="mt-3">
            <a href="{cancel_url}" 
               class="btn btn-outline-danger btn-sm px-4 w-100"
               onclick="return confirm('{_eager("Do you really want to cancel the analysis? All data from this import will be deleted.")}')">
                <i class="bi bi-x-circle me-1"></i> {_eager("Cancel analysis & Delete")}
            </a>
        </div>
        '''

    html = f'''
    <div id="progress-bar-placeholder" {polling_attrs}>
        <div class="progress shadow-sm" style="height: 25px; border-radius: 12px;">
            <div class="progress-bar progress-bar-striped progress-bar-animated {color_class}" 
                 role="progressbar" 
                 style="width: {progress_val}%;" 
                 aria-valuenow="{progress_val}" 
                 aria-valuemin="0" 
                 aria-valuemax="100">
                 {progress_val}%
            </div>
        </div>
        {cancel_html}
    '''
    
    if is_finished:
        review_url = reverse('finance:review_transactions', args=[latest_batch.id])
        html += f'''
        <p class="text-center mt-2 text-success fw-bold">
            <i class="bi bi-check-circle-fill me-1"></i>{_eager("Analysis complete!")}
        </p>
        <div class="mt-4 animate__animated animate__bounceIn">
             <a href="{review_url}" class="btn btn-success fw-bold shadow-lg px-5 py-3">
                <i class="bi bi-check-all me-2"></i>{_eager("View transactions")}
            </a>
        </div>
        '''
    elif is_error:
        upload_url = reverse('finance:import_transactions')
        error_msg = cache.get(f"import_error_{request.user.id}", _eager("Unbekannter Fehler"))
        html += f'''
        <p class="text-center mt-2 text-danger fw-bold">{_eager("Analysis failed")}</p>
        <div class="alert alert-danger mt-3 small">
            <code>{error_msg}</code>
        </div>
        <div class="mt-3">
            <a href="{upload_url}" class="btn btn-outline-danger btn-sm px-4">
                <i class="bi bi-arrow-left me-2"></i>{_eager("Back to upload")}
            </a>
        </div>
        '''
    else:
        html += f'<p class="text-center mt-2 text-muted small fw-bold">{_eager("AI is analyzing data...")} ({progress_val}%)</p>'

    # IMPORTANT: Close the placeholder div!
    html += f'''
        </div>
        <!-- Update the log window via OOB (Out of Band) swap -->
        <div id="ai-log-stream" hx-swap-oob="innerHTML">
            {log_content.replace("\n", "<br>")}
        </div>
    '''
    return HttpResponse(html)

@login_required
def import_search_as_group(request, batch_id):
    """
    Takes a search query and merges all matching (mapping) transactions 
    into a single 'Ready' transaction, while also learning the filter.
    """
    batch = get_object_or_404(ImportBatch, id=batch_id, user=request.user)
    q = request.POST.get('q', '').strip()
    target_name = request.POST.get('target_name', '').strip()
    category_id = request.POST.get('category_id')
    make_recurring = request.POST.get('make_recurring') == 'on'  # Checkbox value
    
    if not (q and target_name and category_id):
        return HttpResponse('<div class="alert alert-danger small">Bitte alle Felder ausfüllen.</div>', status=400)
    
    category = get_object_or_404(Category, id=category_id)
    
    # 1. Update/Create Filter
    filt = ImportFilter.objects.filter(user=request.user, target_name=target_name).first()
    created = False
    if not filt:
        filt = ImportFilter.objects.create(
            user=request.user,
            target_name=target_name,
            category=category,
            search_query=q
        )
        created = True
    if not created:
        terms = [t.strip().upper() for t in filt.search_query.split(';') if t.strip()]
        if q.upper() not in terms:
            filt.search_query = f"{filt.search_query};{q}"
            filt.save()
            
    # --- Bridge to Finance Plan ---
    if make_recurring:
        # Create/Update CashFlowSource
        cf, cf_created = CashFlowSource.objects.get_or_create(
            user=request.user,
            name=target_name,
            defaults={
                'value': Decimal('0.00'),
                'category': category,
                'is_income': False
            }
        )
        # Update amount if new or zero
        if cf_created or cf.value == 0:
            # Re-sum the matches
            matches_for_sum = batch.transactions.filter(
                is_ignored=False, 
                category__isnull=True, 
                description__icontains=q
            )
            cf.value = abs(sum(m.amount for m in matches_for_sum))
            cf.save()
            
        filt.linked_cash_flow = cf
        filt.save()

    # 2. Find matching transactions (Mapping Only)
    # CRITICAL: We skip transactions that already have a category (manually assigned)
    matches = batch.transactions.filter(
        is_ignored=False, 
        category__isnull=True, 
        description__icontains=q
    )
    
    if not matches.exists():
        return HttpResponse('<div class="alert alert-warning small p-2 m-0 border-0">No further uncategorized transactions found.</div>')

    # 3. Create or Update Consolidated Record (Ready Pane)
    from collections import defaultdict
    months_map = defaultdict(list)
    for m in matches:
        key = (m.date.year, m.date.month)
        months_map[key].append(m)
        
    for month_key, month_matches in months_map.items():
        total_amount = sum(m.amount for m in month_matches)
        total_count = sum(m.integration_count for m in month_matches)
        all_terms = "; ".join(set(m.description for m in month_matches))
        
        # Look for existing Ready record for this target/month
        ready_rec = batch.transactions.filter(
            description=target_name,
            date__year=month_key[0],
            date__month=month_key[1],
            category=category,
            is_ignored=False
        ).first()

        if ready_rec:
            ready_rec.amount += total_amount
            ready_rec.integration_count += total_count
            if ready_rec.matched_terms:
                ready_rec.matched_terms = f"{ready_rec.matched_terms}; {all_terms}"
            else:
                ready_rec.matched_terms = all_terms
            ready_rec.save()
        else:
            PendingTransaction.objects.create(
                batch=batch,
                date=month_matches[0].date, # Representative date
                description=target_name,
                amount=total_amount,
                is_income=(total_amount > 0),
                category=category,
                integration_count=total_count,
                matched_terms=all_terms,
                is_ignored=False
            )
            
    # 4. Mark originals as handled/hidden so they disappear from search results
    matches.update(is_ignored=True)
    
    # 5. Return success trigger. The front-end handles the actual re-render via HTMX events.
    response = HttpResponse("") 
    response['HX-Trigger'] = 'import-updated'
    return response

@login_required
def delete_all_temporary_data(request):
    """
    Deletes all ImportBatch objects (and cascading PendingTransactions) 
    for the current user that haven't been applied yet.
    """
    batches = ImportBatch.objects.filter(user=request.user, is_applied=False)
    count = batches.count()
    batches.delete()
    
    # Also clear any stuck progress indicators in the cache
    cache_key = f"import_progress_{request.user.id}"
    cache.delete(cache_key)
    
    messages.success(request, _(f"{count} temporary import records have been deleted."))
    return redirect('finance:import_transactions')

@login_required
def import_filters_list(request):
    filters = ImportFilter.objects.filter(user=request.user).select_related('category', 'linked_cash_flow').order_by('target_name')
    categories = Category.objects.all()
    
    # Pre-fill values from GET if redirected from review
    pre_query = request.GET.get('pre_query', '')
    pre_name = request.GET.get('pre_name', '')
    batch_id = request.GET.get('batch_id', '')
    
    return render(request, 'finance/import_filters.html', {
        'filters': filters,
        'categories': categories,
        'pre_query': pre_query,
        'pre_name': pre_name,
        'batch_id': batch_id,
        'cash_flows': CashFlowSource.objects.filter(user=request.user).order_by('name')
    })

@login_required
def add_import_filter(request):
    if request.method == 'POST':
        query = request.POST.get('search_query')
        name = request.POST.get('target_name')
        cat_id = request.POST.get('category')
        batch_id = request.POST.get('batch_id')
        cf_id = request.POST.get('linked_cash_flow')
        
        category = Category.objects.filter(id=cat_id).first() if cat_id else None
        linked_cf = CashFlowSource.objects.filter(id=cf_id, user=request.user).first() if cf_id else None
        
        f = ImportFilter.objects.create(
            user=request.user,
            search_query=query,
            target_name=name,
            category=category,
            linked_cash_flow=linked_cf
        )
        messages.success(request, _("Filter added successfully."))
        
        # HTMX support: Return the row and close modal
        if request.headers.get('HX-Request'):
            response = render(request, 'finance/partials/import_filter_row.html', {'f': f, 'hx_pob': True})
            response['HX-Trigger'] = 'filterAdded'
            return response

        # Smart Redirect fallback
        if batch_id:
            return redirect(f"{reverse('finance:import_filters_list')}?batch_id={batch_id}")
            
    return redirect('finance:import_filters_list')

@login_required
def edit_import_filter(request, filter_id):
    f = get_object_or_404(ImportFilter, id=filter_id, user=request.user)
    batch_id = request.POST.get('batch_id') or request.GET.get('batch_id')
    
    if request.method == 'POST':
        f.search_query = request.POST.get('search_query')
        f.target_name = request.POST.get('target_name')
        cat_id = request.POST.get('category')
        f.category = Category.objects.filter(id=cat_id).first() if cat_id else None
        cf_id = request.POST.get('linked_cash_flow')
        f.linked_cash_flow = CashFlowSource.objects.filter(id=cf_id, user=request.user).first() if cf_id else None
        f.save()
        messages.success(request, _("Filter updated successfully."))
        
        # HTMX support: Update row and close modal
        if request.headers.get('HX-Request'):
            response = render(request, 'finance/partials/import_filter_row.html', {'f': f, 'hx_pob': True})
            response['HX-Trigger'] = 'filterUpdated'
            return response

        if batch_id:
            return redirect(f"{reverse('finance:import_filters_list')}?batch_id={batch_id}")
        return redirect('finance:import_filters_list')

    return redirect('finance:import_filters_list')

@login_required
def delete_import_filter(request, filter_id):
    f = get_object_or_404(ImportFilter, id=filter_id, user=request.user)
    batch_id = request.GET.get('batch_id')
    f.delete()
    messages.success(request, _("Filter deleted."))
    if batch_id:
        return redirect(f"{reverse('finance:import_filters_list')}?batch_id={batch_id}")
    return redirect('finance:import_filters_list')

@login_required
def quick_create_category(request):
    """
    HTMX view to create a category and return an OOB swap for all dropdowns.
    """
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        color = request.POST.get('color', '#6c757d')
        
        if not name:
            return HttpResponse('<div class="alert alert-danger small p-2">Name fehlt!</div>', status=400)
            
        # 1. Prevent duplicate categories (case-insensitive check)
        category, created = Category.objects.get_or_create(
            name__iexact=name,
            defaults={'name': name, 'color': color}
        )
        
        # Build OOB response for ALL category dropdowns
        # 1. Update the original dropdown (regular response)
        # 2. Update OTHER dropdowns (OOB)
        # We'll return a special fragment that hx-swap-oob="beforeend:.category-select"
        
        new_option = f'<option value="{category.id}" selected>{category.name}</option>'
        
        html = f'''
            {new_option}
            <div hx-swap-oob="beforeend:.category-select">
                {new_option}
            </div>
            <div hx-swap-oob="innerHTML:#quick-cat-msg">
                <span class="text-success small"><i class="bi bi-check-circle"></i> Kategorie "{name}" erstellt!</span>
            </div>
        '''
        return HttpResponse(html)
    return HttpResponse(status=405)

@login_required
def quick_create_cash_flow(request):
    """
    HTMX view to quickly create a CashFlowSource and return it as an <option>.
    """
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        value = request.POST.get('value', '0').replace(',', '.')
        is_income = request.POST.get('is_income') == 'on'
        
        if not name:
            return HttpResponse('<div class="alert alert-danger small p-2">Name fehlt!</div>', status=400)
            
        try:
            val = Decimal(value)
        except:
            val = Decimal('0.00')

        cf = CashFlowSource.objects.create(
            user=request.user,
            name=name,
            value=val,
            is_income=is_income,
            frequency='monthly'
        )
        
        # Build OOB response for ALL CashFlow dropdowns
        new_option = f'<option value="{cf.id}" selected>{cf.name} ({cf.value} €)</option>'
        
        html = f'''
            {new_option}
            <div hx-swap-oob="beforeend:.cashflow-select">
                {new_option}
            </div>
            <div hx-swap-oob="innerHTML:#quick-cf-msg">
                <span class="text-success small"><i class="bi bi-check-circle"></i> Plan-Eintrag "{name}" erstellt!</span>
            </div>
        '''
        return HttpResponse(html)
    return HttpResponse(status=405)

@login_required
def delete_import_batch(request, batch_id):
    batch = get_object_or_404(ImportBatch, id=batch_id, user=request.user)
    batch.delete()
    messages.success(request, _("Import batch deleted."))
    return redirect('finance:import_transactions')

@login_required
def delete_all_import_history(request):
    """
    Deletes ALL ImportBatch objects (and cascading PendingTransactions) 
    for the current user, including applied ones.
    """
    batches = ImportBatch.objects.filter(user=request.user)
    count = batches.count()
    batches.delete()
    
    # Also clear any stuck progress indicators in the cache
    cache_key = f"import_progress_{request.user.id}"
    cache.delete(cache_key)
    
    messages.success(request, _("Gesamte Import-Historie (%(count)s Batches) wurde gelöscht.") % {'count': count})
    return redirect('finance:import_transactions')
def dynamic_theme_css(request):
    """
    Returns a dynamic CSS file based on the user's profile settings.
    This allows the browser to cache the CSS and prevents the middleware
    from having to inject large blocks of text into every HTML response.
    """
    try:
        if request.user.is_authenticated:
            profile = request.user.profile
            gs = profile.gradient_start or '#6610f2'
            ge = profile.gradient_end or '#0d6efd'
        else:
            gs = '#6610f2'
            ge = '#0d6efd'
    except Exception:
        gs = '#6610f2'
        ge = '#0d6efd'

    css_content = f"""
        @import url("https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.min.css");

        .admin-interface #header {{
            background: linear-gradient(135deg, {gs} 0%, {ge} 100%) !important;
        }}
        /* Apply start color to the specific group of selectors provided by the user */
        .admin-interface .module h2, 
        .admin-interface .module caption, 
        .admin-interface .module.collapse details summary, 
        .admin-interface .module.filtered h2 {{
            background: {gs} !important;
            border-color: {gs} !important;
            color: #ffffff !important;
        }}
        #header h1 a, #header #user-tools, #header #user-tools a {{
            color: #ffffff !important;
        }}
        /* Apply start color to breadcrumbs */
        .breadcrumbs {{
            background: {gs} !important;
            color: #ffffff !important;
        }}
        .breadcrumbs a {{
            color: #ffffff !important;
            opacity: 0.9;
        }}
        .admin-interface .module.collapse details summary:hover {{
            opacity: 0.9 !important;
        }}
        /* Hide the logo on the fly */
        #header #branding img, 
        #header #branding svg,
        .admin-interface #header #branding img,
        .admin-interface #header #branding svg {{
            display: none !important;
        }}
        /* Ensure the branding text is white and layout flexes */
        #site-name a {{ color: white !important; }}
        .admin-interface #branding {{
            display: flex !important;
            align-items: center !important;
            flex-wrap: wrap !important;
            gap: 15px !important;
        }}

        /* Dashboard Link in Admin Header */
        .dashboard-link-admin {{
            color: rgba(255, 255, 255, 0.95) !important;
            text-transform: none !important;
            font-size: 15px !important;
            font-weight: 500 !important;
            font-family: system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", "Noto Sans", "Liberation Sans", Arial, sans-serif, "Apple Color Emoji", "Segoe UI Emoji", "Segoe UI Symbol", "Noto Color Emoji" !important;
            text-decoration: none !important;
            border: none !important;
            display: inline-flex !important;
            align-items: center !important;
            margin-left: 5px !important;
            white-space: nowrap !important;
            transition: all 0.2s ease !important;
            vertical-align: middle !important;
        }}
        .dashboard-link-admin:hover {{
            color: #ffffff !important;
            opacity: 1 !important;
            text-shadow: 0 0 10px rgba(255,255,255,0.3) !important;
            text-decoration: none !important;
        }}
        .dashboard-link-admin svg {{
            margin-right: 0.25rem !important; /* matches me-1 */
        }}

        /* Hide redundant admin header elements */
        #user-tools a[href="/"], 
        #user-tools a[href="/admin/"],
        .viewsite-link,
        #language-chooser,
        .language-chooser,
        form#language-chooser-form {{
            display: none !important;
        }}

        /* Tame the Django Admin Calendar size */
        .calendarbox {{
            font-size: 0.75rem !important;
            z-index: 1100 !important;
            width: auto !important;
        }}
        .calendarbox table {{
            margin: 0 !important;
            width: 100% !important;
        }}
        .calendarbox table th, .calendarbox table td {{
            padding: 2px !important;
            font-size: 0.7rem !important;
        }}
        .calendar-shortcuts {{
            font-size: 0.65rem !important;
            line-height: 1.2 !important;
            padding: 3px 0 !important;
        }}
        .calendar-caption {{
            font-size: 0.75rem !important;
            padding: 3px !important;
            font-weight: bold !important;
        }}
        .clockbox {{
            font-size: 0.75rem !important;
            z-index: 1100 !important;
        }}

        /* Fix admin-interface forcing permanent horizontal scrollbar with empty arrows */
        .admin-interface .inline-related.tabular {{
            overflow-x: visible !important;
            overflow-y: visible !important;
        }}
        .admin-interface .inline-group[data-inline-type="tabular"] {{
            overflow-x: auto !important;
            scrollbar-width: thin;
        }}
        .inline-group .tabular .wrapper {{
            overflow-x: auto !important;
            scrollbar-width: thin;
        }}
        .inline-group .tabular fieldset.module table {{
            width: 100% !important;
            min-width: 0 !important;
        }}
    """
    return HttpResponse(css_content, content_type="text/css")


from .forms import CashFlowSourceForm, OneTimeEventForm
from django.db import transaction

@login_required
def cash_flow_list(request):
    user = request.user
    profile = user.profile
    today = timezone.now().date()
    current_year = today.year
    
    # 1. Fetch Manual Cash Flow Sources
    manual_cfs = list(user.cash_flows.select_related('category').order_by('-is_income', 'category__name', 'name'))
    categories = Category.objects.all().order_by('name')
    
    # Identify latest entry for each (name, is_income) for annual adjustment wizard
    latest_map = {}
    for cf in sorted(manual_cfs, key=lambda x: (x.name.lower(), x.is_income, x.start_date or datetime.date(1900, 1, 1), x.id), reverse=True):
        key = (cf.name.lower(), cf.is_income)
        if key not in latest_map:
            latest_map[key] = cf.id

    for cf in manual_cfs:
        cf.is_latest = (cf.id == latest_map.get((cf.name.lower(), cf.is_income)))
    
    # 2. Build Unified Items List (Manual + Pensions + Real Estate + Assets + Physical Assets + Loans)
    unified_items = []
    
    # 2a. Manual Cash Flows
    for cf in manual_cfs:
        unified_items.append({
            'id': f"manual_{cf.id}",
            'raw_id': cf.id,
            'name': cf.name,
            'value': Decimal(str(cf.value)),
            'monthly_amount': Decimal(str(cf.monthly_amount)),
            'exact_monthly_amount': cf.exact_monthly_amount,
            'yearly_amount': Decimal(str(cf.yearly_amount)),
            'is_income': cf.is_income,
            'frequency': cf.frequency,
            'frequency_display': str(cf.get_frequency_display()),
            'category_id': cf.category.id if cf.category else None,
            'category_name': cf.category.name if cf.category else '',
            'category_translated': cf.category.translated_name if cf.category else '-',
            'start_date': cf.start_date,
            'end_date': cf.end_date,
            'is_inflation_adjusted': cf.is_inflation_adjusted,
            'notes': cf.notes or '',
            'source_type': 'manual',
            'source_label': str(_('Manual')),
            'edit_url': '',
            'can_edit': True,
            'can_wizard': True,
        })
        
    # 2b. Pensions
    for p in user.pensions.all():
        if p.monthly_contribution and p.monthly_contribution > 0:
            unified_items.append({
                'id': f"pension_contrib_{p.id}",
                'raw_id': p.id,
                'name': f"{_('Savings contribution')}: {p.provider}",
                'value': Decimal(str(p.monthly_contribution)),
                'monthly_amount': Decimal(str(p.monthly_contribution)),
                'is_income': False,
                'frequency': 'monthly',
                'frequency_display': str(_('Monthly')),
                'category_id': None,
                'category_name': 'Rente',
                'category_translated': str(_('Pension & Provision')),
                'start_date': None,
                'end_date': p.contribution_end_date,
                'is_inflation_adjusted': p.is_indexed,
                'notes': f"{_('Pension model')}: {p.provider}",
                'source_type': 'pension',
                'source_label': str(_('Pension (Contribution)')),
                'edit_url': f"/admin/finance/pension/{p.id}/change/",
                'can_edit': False,
                'can_wizard': False,
            })
        if p.expected_payout_at_retirement and p.expected_payout_at_retirement > 0:
            unified_items.append({
                'id': f"pension_payout_{p.id}",
                'raw_id': p.id,
                'name': f"{_('Pension payout')}: {p.provider}",
                'value': Decimal(str(p.expected_payout_at_retirement)),
                'monthly_amount': Decimal(str(p.expected_payout_at_retirement)),
                'is_income': True,
                'frequency': 'monthly',
                'frequency_display': str(_('Monthly')),
                'category_id': None,
                'category_name': 'Rente',
                'category_translated': str(_('Pension & Provision')),
                'start_date': p.start_payout_date,
                'end_date': None,
                'is_inflation_adjusted': p.is_indexed,
                'notes': f"{_('Pension model')}: {p.provider}",
                'source_type': 'pension',
                'source_label': str(_('Pension (Payout)')),
                'edit_url': f"/admin/finance/pension/{p.id}/change/",
                'can_edit': False,
                'can_wizard': False,
            })

    # 2c. Real Estate
    for re in user.real_estates.all():
        if re.rental_income_monthly and re.rental_income_monthly > 0:
            unified_items.append({
                'id': f"re_income_{re.id}",
                'raw_id': re.id,
                'name': f"{_('Rental income')}: {re.name}",
                'value': Decimal(str(re.rental_income_monthly)),
                'monthly_amount': Decimal(str(re.rental_income_monthly)),
                'is_income': True,
                'frequency': 'monthly',
                'frequency_display': str(_('Monthly')),
                'category_id': None,
                'category_name': 'Immobilien',
                'category_translated': str(_('Real Estate')),
                'start_date': re.acquisition_date,
                'end_date': re.sale_date,
                'is_inflation_adjusted': False,
                'notes': f"{_('Real estate model')}: {re.name}",
                'source_type': 'real_estate',
                'source_label': str(_('Real Estate (Rent)')),
                'edit_url': f"/admin/finance/realestate/{re.id}/change/",
                'can_edit': False,
                'can_wizard': False,
            })
        if re.maintenance_costs_monthly and re.maintenance_costs_monthly > 0:
            unified_items.append({
                'id': f"re_expense_{re.id}",
                'raw_id': re.id,
                'name': f"{_('Maintenance')}: {re.name}",
                'value': Decimal(str(re.maintenance_costs_monthly)),
                'monthly_amount': Decimal(str(re.maintenance_costs_monthly)),
                'is_income': False,
                'frequency': 'monthly',
                'frequency_display': str(_('Monthly')),
                'category_id': None,
                'category_name': 'Immobilien',
                'category_translated': str(_('Real Estate')),
                'start_date': re.acquisition_date,
                'end_date': re.sale_date,
                'is_inflation_adjusted': False,
                'notes': f"{_('Real estate model')}: {re.name}",
                'source_type': 'real_estate',
                'source_label': str(_('Real Estate (Costs)')),
                'edit_url': f"/admin/finance/realestate/{re.id}/change/",
                'can_edit': False,
                'can_wizard': False,
            })
        if re.ancillary_costs_monthly and re.ancillary_costs_monthly > 0:
            unified_items.append({
                'id': f"re_ancillary_{re.id}",
                'raw_id': re.id,
                'name': f"{_('Ancillary Costs')}: {re.name}",
                'value': Decimal(str(re.ancillary_costs_monthly)),
                'monthly_amount': Decimal(str(re.ancillary_costs_monthly)),
                'is_income': False,
                'frequency': 'monthly',
                'frequency_display': str(_('Monthly')),
                'category_id': None,
                'category_name': 'Immobilien',
                'category_translated': str(_('Real Estate')),
                'start_date': re.acquisition_date,
                'end_date': re.sale_date,
                'is_inflation_adjusted': False,
                'notes': f"{_('Real estate model')}: {re.name}",
                'source_type': 'real_estate',
                'source_label': str(_('Real Estate (Costs)')),
                'edit_url': f"/admin/finance/realestate/{re.id}/change/",
                'can_edit': False,
                'can_wizard': False,
            })

    # 2d. Assets (Withdrawals)
    for a in user.assets.all():
        if a.withdrawal_amount and a.withdrawal_amount > 0:
            unified_items.append({
                'id': f"asset_withdrawal_{a.id}",
                'raw_id': a.id,
                'name': f"{_('Withdrawal')}: {a.name}",
                'value': Decimal(str(a.withdrawal_amount)),
                'monthly_amount': Decimal(str(a.withdrawal_amount)),
                'is_income': True,
                'frequency': 'monthly',
                'frequency_display': str(_('Monthly')),
                'category_id': None,
                'category_name': 'Vermögen',
                'category_translated': str(_('Asset withdrawal')),
                'start_date': a.withdrawal_start_date,
                'end_date': None,
                'is_inflation_adjusted': False,
                'notes': f"{_('Withdrawal model')}: {a.name}",
                'source_type': 'asset',
                'source_label': str(_('Withdrawal')),
                'edit_url': f"/admin/finance/asset/{a.id}/change/",
                'can_edit': False,
                'can_wizard': False,
            })

    # 2e. Physical Assets
    for pa in user.physical_assets.all():
        if pa.storage_costs_monthly and pa.storage_costs_monthly > 0:
            unified_items.append({
                'id': f"pa_expense_{pa.id}",
                'raw_id': pa.id,
                'name': f"{_('Storage costs')}: {pa.name}",
                'value': Decimal(str(pa.storage_costs_monthly)),
                'monthly_amount': Decimal(str(pa.storage_costs_monthly)),
                'is_income': False,
                'frequency': 'monthly',
                'frequency_display': str(_('Monthly')),
                'category_id': None,
                'category_name': 'Sachwerte',
                'category_translated': str(_('Physical Assets')),
                'start_date': pa.acquisition_date,
                'end_date': pa.sale_date,
                'is_inflation_adjusted': False,
                'notes': f"{_('Physical asset model')}: {pa.name}",
                'source_type': 'physical_asset',
                'source_label': str(_('Physical Asset (Costs)')),
                'edit_url': f"/admin/finance/physicalasset/{pa.id}/change/",
                'can_edit': False,
                'can_wizard': False,
            })

    # 2f. Loans
    for loan in user.loans.all():
        if loan.monthly_installment and loan.monthly_installment > 0:
            unified_items.append({
                'id': f"loan_{loan.id}",
                'raw_id': loan.id,
                'name': f"{_('Loan installment')}: {loan.name}",
                'value': Decimal(str(loan.monthly_installment)),
                'monthly_amount': Decimal(str(loan.monthly_installment)),
                'is_income': False,
                'frequency': 'monthly',
                'frequency_display': str(_('Monthly')),
                'category_id': None,
                'category_name': 'Kredite',
                'category_translated': str(_('Loans & Debts')),
                'start_date': loan.start_date,
                'end_date': loan.end_date,
                'is_inflation_adjusted': False,
                'notes': f"{_('Loan model')}: {loan.name}",
                'source_type': 'loan',
                'source_label': str(_('Loan installment')),
                'edit_url': f"/admin/finance/loan/{loan.id}/change/",
                'can_edit': False,
                'can_wizard': False,
            })

    # 2g. Unlinked active Insurance Policies
    for ins in user.insurances.filter(is_active=True, include_in_cashflow=True, linked_cash_flow__isnull=True):
        if ins.premium_amount and ins.premium_amount > 0:
            unified_items.append({
                'id': f"ins_{ins.id}",
                'raw_id': ins.id,
                'name': f"{_('Insurance')}: {ins.name}",
                'value': Decimal(str(ins.premium_amount)),
                'monthly_amount': Decimal(str(ins.monthly_premium_amount)),
                'exact_monthly_amount': ins.exact_monthly_premium_amount,
                'yearly_amount': Decimal(str(ins.yearly_premium_amount)),
                'is_income': False,
                'frequency': ins.payment_frequency,
                'frequency_display': str(ins.get_payment_frequency_display()),
                'category_id': None,
                'category_name': 'Versicherungen und Bank',
                'category_translated': str(_('Versicherungen und Bank')),
                'start_date': ins.start_date,
                'end_date': ins.end_date,
                'is_inflation_adjusted': False,
                'notes': f"{_('Insurance policy')}: {ins.name}",
                'source_type': 'insurance',
                'source_label': str(_('Insurance')),
                'edit_url': f"/admin/finance/insurancepolicy/{ins.id}/change/",
                'can_edit': False,
                'can_wizard': False,
            })

    # 3. Determine available years
    years_set = {current_year - 2, current_year - 1, current_year, current_year + 1, current_year + 2}
    for item in unified_items:
        if item['start_date']:
            years_set.add(item['start_date'].year)
        if item['end_date']:
            years_set.add(item['end_date'].year)
    available_years = sorted(list(years_set), reverse=True)
    
    # Read year filter parameter (defaulting to current year)
    selected_year_str = request.GET.get('year', str(current_year))
    try:
        selected_year_val = int(selected_year_str)
    except (ValueError, TypeError):
        selected_year_val = 'all'
    
    monthly_income_sum = Decimal('0.00')
    monthly_expense_sum = Decimal('0.00')
    yearly_income_sum = Decimal('0.00')
    yearly_expense_sum = Decimal('0.00')
    
    kpi_year = current_year if selected_year_val == 'all' else int(selected_year_val)
    kpi_year_start = datetime.date(kpi_year, 1, 1)
    kpi_year_end = datetime.date(kpi_year, 12, 31)

    for item in unified_items:
        # 1. Table visibility (follows the selected year filter)
        if selected_year_val == 'all':
            is_active = True
            is_currently_running = not item['end_date'] or item['end_date'] >= today
        else:
            target_year = int(selected_year_val)
            year_start = datetime.date(target_year, 1, 1)
            year_end = datetime.date(target_year, 12, 31)
            
            # An item is active in target_year if its validity window overlaps target_year
            is_active = (not item['start_date'] or item['start_date'] <= year_end) and (not item['end_date'] or item['end_date'] >= year_start)
            # An item is currently running in target_year if it has not expired before target_year_end
            is_currently_running = is_active and (not item['end_date'] or item['end_date'] >= (today if target_year == current_year else year_end))
                
        item['is_active_in_selected_year'] = is_active
        item['is_expired_in_selected_year'] = not is_currently_running

        # 2. KPI cards: always scoped to current_year when 'all' is selected
        kpi_is_active = (not item['start_date'] or item['start_date'] <= kpi_year_end) and (not item['end_date'] or item['end_date'] >= kpi_year_start)
        kpi_is_running = kpi_is_active and (not item['end_date'] or item['end_date'] >= (today if kpi_year == current_year else kpi_year_end))
        
        if kpi_is_active:
            y_val = item.get('yearly_amount')
            if y_val is None:
                y_val = (item['monthly_amount'] * Decimal('12')).quantize(Decimal('0.01'))
            m_exact = item.get('exact_monthly_amount')
            if m_exact is None:
                m_exact = item['monthly_amount']
            
            # Only add to MONTHLY metric cards if the item is currently active (not expired)
            if kpi_is_running:
                if item['is_income']:
                    monthly_income_sum += m_exact
                else:
                    monthly_expense_sum += m_exact
            
            # Add to YEARLY metric cards
            if item['is_income']:
                yearly_income_sum += y_val
            else:
                yearly_expense_sum += y_val
                
    monthly_income_sum = monthly_income_sum.quantize(Decimal('0.01'))
    monthly_expense_sum = monthly_expense_sum.quantize(Decimal('0.01'))
    monthly_net_surplus = (monthly_income_sum - monthly_expense_sum).quantize(Decimal('0.01'))
    yearly_income_sum = yearly_income_sum.quantize(Decimal('0.01'))
    yearly_expense_sum = yearly_expense_sum.quantize(Decimal('0.01'))
    yearly_net_surplus = (yearly_income_sum - yearly_expense_sum).quantize(Decimal('0.01'))
    
    filtered_items = [item for item in unified_items if item['is_active_in_selected_year']]
    
    from core.theme_engine import get_harmonized_category_maps, harmonize_category_color, get_profile_theme_palette
    _unused_by_name, cat_by_id = get_harmonized_category_maps(profile)
    active_palette = get_profile_theme_palette(profile)

    items_json = []
    for idx_item, item in enumerate(filtered_items):
        s_date_str = item['start_date'].strftime('%Y-%m-%d') if item['start_date'] else ''
        e_date_str = item['end_date'].strftime('%Y-%m-%d') if item['end_date'] else ''
        
        if item['start_date'] and item['end_date']:
            period_fmt = f"{item['start_date'].strftime('%m/%Y')} - {item['end_date'].strftime('%m/%Y')}"
        elif item['start_date']:
            period_fmt = f"{_('from')} {item['start_date'].strftime('%m/%Y')}"
        elif item['end_date']:
            period_fmt = f"{_('until')} {item['end_date'].strftime('%m/%Y')}"
        else:
            period_fmt = str(_("Continuous"))

        cat_style = cat_by_id.get(item['category_id'])
        if not cat_style:
            cat_style = harmonize_category_color(None, idx_item, profile=profile, is_income=item['is_income'], palette=active_palette)

        items_json.append({
            'id': item['id'],
            'raw_id': item['raw_id'],
            'name': item['name'],
            'value': float(item['value']),
            'monthly_amount': float(item['monthly_amount']),
            'yearly_amount': float(item.get('yearly_amount', item['monthly_amount'] * Decimal('12'))),
            'is_income': item['is_income'],
            'frequency': item['frequency'],
            'frequency_display': item['frequency_display'],
            'category_id': item['category_id'],
            'category_name': item['category_name'],
            'category_translated': item['category_translated'],
            'category_badge_bg': cat_style['bg'],
            'category_badge_txt': cat_style['txt'],
            'category_color_hex': cat_style['hex'],
            'start_date': s_date_str,
            'end_date': e_date_str,
            'period_formatted': period_fmt,
            'is_inflation_adjusted': item['is_inflation_adjusted'],
            'notes': item['notes'],
            'source_type': item['source_type'],
            'source_label': item['source_label'],
            'edit_url': item['edit_url'],
            'can_edit': item['can_edit'],
            'can_wizard': item['can_wizard'],
            'is_expired': item['is_expired_in_selected_year']
        })

    # 4. Extract widget color settings from user's dashboard config
    dashboard_config = profile.dashboard_config or {}
    summary_layout = dashboard_config.get('summary_layout', [])
    summary_colors = {}
    for item in summary_layout:
        if isinstance(item, dict) and 'id' in item:
            summary_colors[item['id']] = {
                'bg_color': item.get('bg_color', ''),
                'text_color': item.get('text_color', '')
            }

    income_card_bg = summary_colors.get('monthly_income', {}).get('bg_color') or '#198754'
    income_card_text = summary_colors.get('monthly_income', {}).get('text_color') or '#ffffff'
    income_card_icon = SUMMARY_WIDGETS.get('monthly_income', {}).get('icon', 'bi-graph-up-arrow')

    expense_card_bg = summary_colors.get('monthly_expenses', {}).get('bg_color') or '#dc3545'
    expense_card_text = summary_colors.get('monthly_expenses', {}).get('text_color') or '#ffffff'
    expense_card_icon = SUMMARY_WIDGETS.get('monthly_expenses', {}).get('icon', 'bi-graph-down-arrow')

    surplus_card_icon = SUMMARY_WIDGETS.get('current_assets', {}).get('icon', 'bi-piggy-bank')

    one_time_events_qs = OneTimeEvent.objects.filter(user=user).order_by('date', 'name')
    events_json = [
        {
            'id': ev.id,
            'name': ev.name,
            'value': float(ev.value),
            'date': ev.date.isoformat() if ev.date else '',
            'date_formatted': ev.date.strftime('%d.%m.%Y') if ev.date else '-',
            'description': ev.description or '',
        }
        for ev in one_time_events_qs
    ]

    context = {
        'cash_flows': manual_cfs,
        'cash_flows_json': json.dumps(items_json),
        'one_time_events_json': json.dumps(events_json),
        'one_time_events_count': len(events_json),
        'categories': categories,
        'available_years': available_years,
        'selected_year': selected_year_val,
        'kpi_year': kpi_year,
        'current_year': current_year,
        'monthly_income_sum': monthly_income_sum,
        'monthly_expense_sum': monthly_expense_sum,
        'monthly_net_surplus': monthly_net_surplus,
        'yearly_income_sum': yearly_income_sum,
        'yearly_expense_sum': yearly_expense_sum,
        'yearly_net_surplus': yearly_net_surplus,
        'today': today,
        'form': CashFlowSourceForm(),
        'event_form': OneTimeEventForm(),
        'income_card_bg': income_card_bg,
        'income_card_text': income_card_text,
        'income_card_icon': income_card_icon,
        'expense_card_bg': expense_card_bg,
        'expense_card_text': expense_card_text,
        'expense_card_icon': expense_card_icon,
        'surplus_card_icon': surplus_card_icon,
    }
    return render(request, 'finance/cash_flow_list.html', context)


def _safe_cash_flow_redirect(request, default_tab=None):
    from django.utils.http import url_has_allowed_host_and_scheme
    next_url = (request.POST.get('next') or request.META.get('HTTP_REFERER') or '').strip()
    if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        return redirect(next_url)
    base_url = reverse('finance:cash_flow_list')
    return redirect(f"{base_url}?tab={default_tab}" if default_tab else base_url)


@login_required
def one_time_event_save(request, pk=None):
    user = request.user
    instance = get_object_or_404(OneTimeEvent, id=pk, user=user) if pk else None
    if request.method == 'POST':
        form = OneTimeEventForm(request.POST, instance=instance)
        if form.is_valid():
            ev = form.save(commit=False)
            ev.user = user
            ev.save()
            messages.success(request, _('One-time event saved successfully.'))
        else:
            messages.error(request, _('Error saving one-time event. Please check your inputs.'))
    return _safe_cash_flow_redirect(request, default_tab='events')


@login_required
def one_time_event_delete(request, pk):
    user = request.user
    ev = get_object_or_404(OneTimeEvent, id=pk, user=user)
    if request.method == 'POST':
        ev.delete()
        messages.success(request, _('One-time event deleted.'))
    return _safe_cash_flow_redirect(request, default_tab='events')


@login_required
def cash_flow_save(request, pk=None):
    user = request.user
    instance = get_object_or_404(CashFlowSource, id=pk, user=user) if pk else None
    
    if request.method == 'POST':
        form = CashFlowSourceForm(request.POST, instance=instance)
        if form.is_valid():
            cf = form.save(commit=False)
            cf.user = user
            cf.save()
            messages.success(request, _('Cash flow entry saved successfully.'))
        else:
            messages.error(request, _('Error saving entry. Please check your inputs.'))
    return _safe_cash_flow_redirect(request)


@login_required
def cash_flow_delete(request, pk):
    user = request.user
    cf = get_object_or_404(CashFlowSource, id=pk, user=user)
    if request.method == 'POST':
        cf.delete()
        messages.success(request, _('Cash flow entry deleted.'))
    return _safe_cash_flow_redirect(request)


@login_required
def cash_flow_annual_adjustment(request):
    if request.method == 'POST':
        user = request.user
        selected_ids = request.POST.getlist('selected_items')
        new_start_date_str = request.POST.get('new_start_date')
        adj_percent_str = request.POST.get('adjustment_percent', '0')
        
        if not selected_ids or not new_start_date_str:
            messages.error(request, _('Please select at least one entry and specify a valid new start date.'))
            return redirect('finance:cash_flow_list')
            
        try:
            new_start_date = datetime.datetime.strptime(new_start_date_str, '%Y-%m-%d').date()
            prev_end_date = new_start_date - datetime.timedelta(days=1)
            adj_percent = Decimal(str(adj_percent_str or '0'))
            multiplier = Decimal('1.0') + (adj_percent / Decimal('100'))
        except (ValueError, TypeError):
            messages.error(request, _('Invalid date or percentage value.'))
            return redirect('finance:cash_flow_list')
            
        sources = user.cash_flows.filter(id__in=selected_ids)
        copied_count = 0
        
        with transaction.atomic():
            for cf in sources:
                # Skip entries whose start_date is already >= new_start_date
                # to prevent end_date being set before start_date (e.g. start=01.01.2027, end=31.12.2026)
                if cf.start_date and cf.start_date >= new_start_date:
                    continue

                cf.end_date = prev_end_date
                cf.save()

                # Keep original amount when no percentage adjustment is entered
                if adj_percent == Decimal('0'):
                    new_value = cf.value
                else:
                    new_value = (cf.value * multiplier).quantize(Decimal('0.01'))
                note_suffix = f" [Anpassung ab {new_start_date.strftime('%d.%m.%Y')}]"
                new_notes = ((cf.notes or '') + note_suffix).strip()

                # end_date of new entry = 31.12. of the new start year
                new_end_date = datetime.date(new_start_date.year, 12, 31)

                new_cf = CashFlowSource.objects.create(
                    user=user,
                    name=cf.name,
                    value=new_value,
                    is_income=cf.is_income,
                    frequency=cf.frequency,
                    category=cf.category,
                    owner_role=cf.owner_role,
                    start_date=new_start_date,
                    end_date=new_end_date,
                    is_inflation_adjusted=cf.is_inflation_adjusted,
                    notes=new_notes
                )
                for policy in InsurancePolicy.objects.filter(user=user, linked_cash_flow=cf):
                    policy.linked_cash_flow = new_cf
                    policy.premium_amount = new_cf.value
                    policy.payment_frequency = new_cf.frequency
                    policy.save(update_fields=['linked_cash_flow', 'premium_amount', 'payment_frequency'])
                ImportFilter.objects.filter(user=user, linked_cash_flow=cf).update(linked_cash_flow=new_cf)
                copied_count += 1
                
        messages.success(request, f"{_('Annual adjustment completed successfully.')} {copied_count} {_('entries updated and copied.')}")
    return redirect('finance:cash_flow_list')


@login_required
@require_POST
def cash_reserve_upsert(request):
    from decimal import InvalidOperation
    name = (request.POST.get('name') or '').strip() or str(_('Bargeldreserve Zuhause'))
    raw_val = (request.POST.get('value') or '0').replace(',', '.').strip()
    try:
        val = Decimal(raw_val).quantize(Decimal('0.01'))
        if val < 0:
            val = Decimal('0.00')
    except (InvalidOperation, ValueError):
        messages.error(request, _('Bitte einen gültigen Betrag für die Bargeldreserve eingeben.'))
        return redirect(f"{reverse('finance:pension_plan')}?tab=risk_check")

    is_emergency = request.POST.get('is_emergency_fund') == 'on'
    asset_id = request.POST.get('asset_id')
    asset = None
    if asset_id:
        asset = Asset.objects.filter(user=request.user, id=asset_id).first()
    if not asset:
        asset = Asset.objects.filter(user=request.user, asset_type='cash', name__iexact=name).first()
    if asset:
        asset.name = name
        asset.value = val
        asset.is_emergency_fund = is_emergency
        if not asset.institution:
            asset.institution = str(_('Zuhause / Tresor'))
        asset.save()
        messages.success(request, _(f"Bargeldreserve '{asset.name}' ({val:,.2f} €) aktualisiert."))
    else:
        asset = Asset.objects.create(
            user=request.user,
            name=name,
            asset_type='cash',
            institution=str(_('Zuhause / Tresor')),
            value=val,
            growth_rate=Decimal('0.00'),
            is_emergency_fund=is_emergency,
        )
        messages.success(request, _(f"Bargeldreserve '{asset.name}' ({val:,.2f} €) im Vermögen angelegt."))

    return redirect(f"{reverse('finance:pension_plan')}?tab=risk_check")


@login_required
@require_POST
def elterngeld_apply_view(request):
    from decimal import InvalidOperation
    from dateutil.relativedelta import relativedelta
    from .services_benefits import estimate_elterngeld_monthly
    from .models import TaxAndBenefitConfig

    variant = request.POST.get('variant') if request.POST.get('variant') in {'basis', 'plus'} else 'basis'
    owner_role = request.POST.get('owner_role') if request.POST.get('owner_role') in {'primary', 'partner'} else 'primary'
    has_sibling = request.POST.get('has_sibling_bonus') == 'on'

    raw_net = (request.POST.get('prior_net_monthly') or '0').replace(',', '.').strip()
    try:
        prior_net = Decimal(raw_net)
    except (InvalidOperation, ValueError):
        prior_net = Decimal('0.00')

    try:
        duration_months = max(1, min(32, int(request.POST.get('duration_months') or (12 if variant == 'basis' else 24))))
    except ValueError:
        duration_months = 12 if variant == 'basis' else 24

    raw_start = (request.POST.get('start_date') or '').strip()
    try:
        start_date = datetime.date.fromisoformat(raw_start) if raw_start else timezone.localdate().replace(day=1)
    except ValueError:
        start_date = timezone.localdate().replace(day=1)

    end_date = start_date + relativedelta(months=duration_months) - datetime.timedelta(days=1)

    cfg = TaxAndBenefitConfig.get_active()
    monthly_amount = Decimal(str(estimate_elterngeld_monthly(prior_net, variant=variant, has_sibling_bonus=has_sibling, config=cfg))).quantize(Decimal('0.01'))

    cat_family, _created = Category.objects.get_or_create(
        slug='familie-kinder',
        defaults={'name': 'Familie & Kinder'},
    )
    label_variant = 'ElterngeldPlus' if variant == 'plus' else 'Basiselterngeld'
    CashFlowSource.objects.create(
        user=request.user,
        name=f"{label_variant} ({duration_months} Mt.)",
        value=monthly_amount,
        is_income=True,
        frequency='monthly',
        category=cat_family,
        template_id='inc_elterngeld',
        owner_role=owner_role,
        start_date=start_date,
        end_date=end_date,
        notes=_("Automatisch über Elterngeld-Rechner angelegt (Progressionsvorbehalt § 32b EStG beachten)."),
    )
    messages.success(request, _(f"{label_variant} ({monthly_amount:,.2f} €/Mt., {start_date:%d.%m.%Y}–{end_date:%d.%m.%Y}) in Einnahmen übernommen."))
    return redirect(f"{reverse('finance:pension_plan')}?tab=risk_check")


from .forms import PensionForm

@login_required
def pension_plan_view(request):
    user = request.user
    profile = user.profile
    today = timezone.now().date()
    current_year = today.year

    pensions = list(user.pensions.all().order_by('pension_type', 'provider'))

    # Calculate retirement age & retirement year & simulation max year & life_stage
    retirement_age = profile.retirement_age or 67
    sim_max_age = profile.simulation_max_age or 90
    birth_date = profile.birth_date
    if birth_date:
        user_current_age = today.year - birth_date.year - ((today.month, today.day) < (birth_date.month, birth_date.day))
        years_to_retirement = max(0, retirement_age - user_current_age)
        years_to_sim_max = max(0, sim_max_age - user_current_age)
        retirement_year = current_year + years_to_retirement
        sim_max_year = current_year + years_to_sim_max
    else:
        # Fallback if user birth_date is not configured yet in /profile/
        user_current_age = 40
        years_to_retirement = max(0, retirement_age - user_current_age)
        years_to_sim_max = max(0, sim_max_age - user_current_age)
        retirement_year = current_year + years_to_retirement
        sim_max_year = current_year + years_to_sim_max

    # Life Stage Determination
    if user_current_age >= retirement_age:
        life_stage = 'retirement'  # Already in retirement
    elif years_to_retirement <= 5:
        life_stage = 'transition'   # 0 to 5 years before retirement
    else:
        life_stage = 'accumulation' # More than 5 years to retirement

    # Fetch Snapshots for pensions
    from django.contrib.contenttypes.models import ContentType
    from .models import AssetSnapshot
    ct_pension = ContentType.objects.get_for_model(Pension)

    pension_ids = [p.id for p in pensions]
    snapshots = list(AssetSnapshot.objects.filter(
        user=user,
        content_type=ct_pension,
        object_id__in=pension_ids
    ).order_by('date'))

    # Metrics
    total_statutory_points = Decimal('0.0000')
    statutory_monthly_net = Decimal('0.00')
    statutory_current_monthly_payout = Decimal('0.00')
    private_monthly_net = Decimal('0.00')
    private_current_monthly_payout = Decimal('0.00')
    total_monthly_net = Decimal('0.00')
    total_capital_value = Decimal('0.00')

    for p in pensions:
        # Determine contract start payout year / date
        is_payout_active = False
        if p.start_payout_date and p.start_payout_date <= today:
            is_payout_active = True
        elif p.retirement_age and user_current_age >= p.retirement_age:
            is_payout_active = True
        elif not p.start_payout_date and not p.retirement_age and user_current_age >= retirement_age:
            is_payout_active = True

        if p.pension_type == 'statutory':
            if p.pension_points:
                total_statutory_points += p.pension_points
            if p.expected_payout_at_retirement:
                statutory_monthly_net += p.expected_payout_at_retirement
                if is_payout_active:
                    statutory_current_monthly_payout += p.expected_payout_at_retirement
        else:
            if p.expected_payout_at_retirement:
                private_monthly_net += p.expected_payout_at_retirement
                if is_payout_active:
                    private_current_monthly_payout += p.expected_payout_at_retirement
            if p.current_value:
                total_capital_value += p.current_value

        if p.expected_payout_at_retirement:
            total_monthly_net += p.expected_payout_at_retirement

    current_total_monthly_payout = statutory_current_monthly_payout + private_current_monthly_payout

    # Override life_stage to 'retirement' if user_current_age >= retirement_age or current_total_monthly_payout > 0
    if user_current_age >= retirement_age or current_total_monthly_payout > Decimal('0.00'):
        life_stage = 'retirement'

    from .models import CashFlowSource, RealEstate, PhysicalAsset, Loan, Asset

    all_manual_cfs = list(user.cash_flows.all())
    all_manual_outflows = [cf for cf in all_manual_cfs if not cf.is_income]
    all_manual_inflows = [cf for cf in all_manual_cfs if cf.is_income]
    all_real_estates = list(user.real_estates.all())
    all_physical_assets = list(user.physical_assets.all())
    all_loans = list(user.loans.all())
    all_assets = list(user.assets.all())

    inflation_rate = profile.inflation_rate / Decimal('100.0')

    def calculate_expenses_for_year(y):
        check_date = datetime.date(y, 7, 1) if y != current_year else today
        exp = Decimal('0.00')

        # 1. Manual CashFlowSources (Outflows)
        for cf in all_manual_outflows:
            start_ok = not cf.start_date or cf.start_date <= check_date
            end_ok = not cf.end_date or cf.end_date >= check_date
            if start_ok and end_ok:
                amt = cf.exact_monthly_amount
                if y > current_year and (cf.is_inflation_adjusted or not cf.end_date):
                    years_inf = y - current_year
                    amt = amt * ((Decimal('1.0') + inflation_rate) ** Decimal(str(years_inf)))
                exp += amt

        # 2. Real Estate Maintenance & Ancillary Costs
        for re in all_real_estates:
            if re.is_sold and (not re.sale_date or re.sale_date <= check_date):
                continue
            acq_ok = not re.acquisition_date or re.acquisition_date <= check_date
            sale_ok = not re.sale_date or re.sale_date > check_date
            re_costs = Decimal(str(re.maintenance_costs_monthly or 0)) + Decimal(str(re.ancillary_costs_monthly or 0))
            if acq_ok and sale_ok and re_costs > 0:
                if y > current_year:
                    years_inf = y - current_year
                    re_costs = re_costs * ((Decimal('1.0') + inflation_rate) ** Decimal(str(years_inf)))
                exp += re_costs

        # 3. Physical Asset Storage Costs
        for pa in all_physical_assets:
            if pa.is_sold and (not pa.sale_date or pa.sale_date <= check_date):
                continue
            acq_ok = not pa.acquisition_date or pa.acquisition_date <= check_date
            sale_ok = not pa.sale_date or pa.sale_date > check_date
            if acq_ok and sale_ok and pa.storage_costs_monthly and pa.storage_costs_monthly > 0:
                amt = Decimal(str(pa.storage_costs_monthly))
                if y > current_year:
                    years_inf = y - current_year
                    amt = amt * ((Decimal('1.0') + inflation_rate) ** Decimal(str(years_inf)))
                exp += amt

        # 4. Loans Monthly Installment (no inflation compounding on fixed loan payments)
        for loan in all_loans:
            start_ok = not loan.start_date or loan.start_date <= check_date
            end_ok = not loan.end_date or loan.end_date >= check_date
            if start_ok and end_ok and loan.monthly_installment and loan.monthly_installment > 0:
                exp += Decimal(str(loan.monthly_installment))

        # 5. Pension Monthly Contributions (during accumulation phase)
        for p in pensions:
            if p.monthly_contribution and p.monthly_contribution > 0:
                if not p.contribution_end_date or p.contribution_end_date >= check_date:
                    exp += Decimal(str(p.monthly_contribution))

        # 6. Unlinked Active Insurance Policies
        for ins in user.insurances.filter(is_active=True, include_in_cashflow=True, linked_cash_flow__isnull=True):
            start_ok = not ins.start_date or ins.start_date <= check_date
            end_ok = not ins.end_date or ins.end_date >= check_date
            if start_ok and end_ok and ins.monthly_premium_amount and ins.monthly_premium_amount > 0:
                exp += Decimal(str(ins.monthly_premium_amount))

        return exp

    # Group snapshots by pension object_id and year (taking the LATEST snapshot of the year, not summing)
    pension_increase_rate = profile.pension_increase / Decimal('100.0')
    snapshots_by_pension_year = {}
    for s in snapshots:  # snapshots are already sorted by date ascending
        pid = s.object_id
        y_snap = s.date.year
        if pid not in snapshots_by_pension_year:
            snapshots_by_pension_year[pid] = {}

        stat_net = Decimal('0.00')
        pts = Decimal('0.00')
        if s.expected_payout_net and s.expected_payout_net > 0:
            stat_net = s.expected_payout_net
        elif s.pension_points:
            pts = s.pension_points
            pt_val = s.point_value or Decimal('39.32')
            gross = s.pension_points * pt_val
            stat_net = gross * Decimal('0.885')

        # Overwrite with latest snapshot of that year
        snapshots_by_pension_year[pid][y_snap] = {
            'points': pts,
            'statutory_net': stat_net,
            'value': s.value
        }

    def resolve_pension_payout_for_year(p, y, check_date):
        if p.start_payout_date:
            is_started = p.start_payout_date <= check_date
            p_start_year = p.start_payout_date.year
        elif p.retirement_age and birth_date:
            p_start_year = current_year + max(0, p.retirement_age - user_current_age)
            is_started = y >= p_start_year
        else:
            p_start_year = retirement_year
            is_started = y >= p_start_year

        if not is_started:
            return Decimal('0.00')

        if y < current_year:
            # Prefer latest historical AssetSnapshot up to year y (carry-forward)
            p_snaps = snapshots_by_pension_year.get(p.id, {})
            hist_net = None
            for snap_y in sorted(p_snaps.keys()):
                if snap_y <= y and p_snaps[snap_y].get('statutory_net', Decimal('0.00')) > 0:
                    hist_net = p_snaps[snap_y]['statutory_net']
            if hist_net is not None:
                return hist_net

        if not p.expected_payout_at_retirement:
            return Decimal('0.00')
        years_in_payout = max(0, y - p_start_year)
        rate = pension_increase_rate if p.is_indexed else Decimal('0.00')
        return p.expected_payout_at_retirement * ((Decimal('1.0') + rate) ** Decimal(str(years_in_payout)))

    def calculate_income_for_year(y):
        check_date = datetime.date(y, 7, 1) if y != current_year else today
        total_inc = Decimal('0.00')
        details = {
            'pensions': Decimal('0.00'),
            'salary': Decimal('0.00'),
            'other_income': Decimal('0.00'),
            'real_estate': Decimal('0.00'),
            'assets': Decimal('0.00')
        }

        # 1. Pensions
        for p in pensions:
            p_val = resolve_pension_payout_for_year(p, y, check_date)
            if p_val > 0:
                total_inc += p_val
                details['pensions'] += p_val

        # 2. Manual CashFlowSources (Inflows)
        for cf in all_manual_inflows:
            start_ok = not cf.start_date or cf.start_date <= check_date
            end_ok = not cf.end_date or cf.end_date >= check_date
            if start_ok and end_ok:
                amt = cf.exact_monthly_amount
                if y > current_year and cf.is_inflation_adjusted:
                    years_inf = y - current_year
                    amt = amt * ((Decimal('1.0') + inflation_rate) ** Decimal(str(years_inf)))
                total_inc += amt
                cat_lower = (cf.category.name.lower() if cf.category else '')
                if 'gehalt' in cat_lower or 'lohn' in cat_lower or 'salary' in cat_lower or 'gehalt' in cf.name.lower() or 'lohn' in cf.name.lower():
                    details['salary'] += amt
                else:
                    details['other_income'] += amt

        # 3. Real Estate Rental Income
        for re in all_real_estates:
            acq_ok = not re.acquisition_date or re.acquisition_date <= check_date
            sale_ok = not re.sale_date or re.sale_date >= check_date
            if acq_ok and sale_ok and re.rental_income_monthly and re.rental_income_monthly > 0:
                amt = Decimal(str(re.rental_income_monthly))
                total_inc += amt
                details['real_estate'] += amt

        # 4. Asset Withdrawals
        for a in all_assets:
            if a.withdrawal_amount and a.withdrawal_amount > 0:
                if not a.withdrawal_start_date or a.withdrawal_start_date <= check_date:
                    amt = Decimal(str(a.withdrawal_amount))
                    total_inc += amt
                    details['assets'] += amt

        return total_inc, details

    monthly_expenses_today = calculate_expenses_for_year(current_year).quantize(Decimal('0.01'))
    monthly_expenses_at_retirement = calculate_expenses_for_year(retirement_year).quantize(Decimal('0.01'))

    monthly_income_today, income_today_details = calculate_income_for_year(current_year)
    monthly_income_at_retirement, income_retirement_details = calculate_income_for_year(retirement_year)
    monthly_income_today = monthly_income_today.quantize(Decimal('0.01'))
    monthly_income_at_retirement = monthly_income_at_retirement.quantize(Decimal('0.01'))

    # Target payout sum across contracts (or fallback to profile / total)
    contract_targets_sum = sum([p.target_pension_payout for p in pensions if p.target_pension_payout])
    if contract_targets_sum and contract_targets_sum > Decimal('0.00'):
        target_monthly_payout = contract_targets_sum
    else:
        target_monthly_payout = profile.target_pension_payout if profile.target_pension_payout else total_monthly_net

    # Inflate today's target payout to retirement year
    if years_to_retirement > 0:
        inflation_factor = (Decimal('1.0') + inflation_rate) ** Decimal(str(years_to_retirement))
    else:
        inflation_factor = Decimal('1.0')
    target_monthly_payout_inflated = (target_monthly_payout * inflation_factor).quantize(Decimal('0.01')) if target_monthly_payout else Decimal('0.00')

    # Total income at retirement (Pensions + Rental income + Continuing inflows + Asset withdrawals)
    # This reflects the true total income available in retirement
    total_retirement_income = monthly_income_at_retirement

    # Net surplus / gap calculation
    current_pension_gap = (target_monthly_payout - monthly_income_today).quantize(Decimal('0.01')) if target_monthly_payout else Decimal('0.00')
    future_pension_gap = (target_monthly_payout_inflated - total_retirement_income).quantize(Decimal('0.01')) if target_monthly_payout_inflated else Decimal('0.00')

    if life_stage == 'retirement':
        # In retirement: Compare current flowing total income vs current expenses & target
        current_net_surplus = (monthly_income_today - monthly_expenses_today).quantize(Decimal('0.01'))
        pension_gap = current_pension_gap
    else:
        # In accumulation: Compare projected total retirement income vs target at retirement
        pension_gap = future_pension_gap
        current_net_surplus = (monthly_income_today - monthly_expenses_today).quantize(Decimal('0.01'))

    # Build historical & forecast timeline up to simulation_max_year
    earliest_snap_year = min([s.date.year for s in snapshots]) if snapshots else current_year - 5
    start_year = min(earliest_snap_year, current_year - 3)
    end_year = max(sim_max_year, current_year + 5)
    timeline_years = list(range(start_year, end_year + 1))

    # Statutory Pensions dynamic dataset creation
    statutory_pensions = [p for p in pensions if p.pension_type == 'statutory']
    statutory_datasets = []
    palette_stat = ['#fd7e14', '#0d6efd', '#20c997', '#e83e8c', '#6610f2']

    inflation_rate = profile.inflation_rate / Decimal('100.0')

    for idx, sp in enumerate(statutory_pensions):
        sp_series = []
        sp_base_net = sp.expected_payout_at_retirement or Decimal('0.00')
        color = palette_stat[idx % len(palette_stat)]

        # Determine payout start year for this statutory pension
        if sp.start_payout_date:
            sp_start_year = sp.start_payout_date.year
        elif sp.retirement_age and birth_date:
            sp_start_year = current_year + max(0, sp.retirement_age - (today.year - birth_date.year - ((today.month, today.day) < (birth_date.month, birth_date.day))))
        else:
            sp_start_year = retirement_year

        # Track last known historical claim to carry forward smoothly
        last_known_snap_net = None

        for y in timeline_years:
            if y < current_year:
                y_snap = snapshots_by_pension_year.get(sp.id, {}).get(y)
                if y_snap and y_snap['statutory_net'] > 0:
                    val = float(y_snap['statutory_net'])
                    last_known_snap_net = y_snap['statutory_net']
                else:
                    val = float(last_known_snap_net) if last_known_snap_net else None
            elif y < sp_start_year:
                # Before retirement start: compound claim from current_year to y using pension_increase_rate
                years_from_now = y - current_year
                base_claim = last_known_snap_net if (last_known_snap_net and last_known_snap_net > 0) else sp_base_net
                if base_claim and base_claim > 0:
                    compounded_claim = base_claim * ((Decimal('1.0') + pension_increase_rate) ** Decimal(str(years_from_now)))
                    val = float(compounded_claim.quantize(Decimal('0.01')))
                else:
                    val = 0.0
            else:
                # At/After retirement start: compound from current_year to y
                years_from_now = y - current_year
                if sp_base_net > 0:
                    compounded_payout = sp_base_net * ((Decimal('1.0') + pension_increase_rate) ** Decimal(str(years_from_now)))
                    val = float(compounded_payout.quantize(Decimal('0.01')))
                else:
                    val = 0.0
            sp_series.append(val)

        statutory_datasets.append({
            'label': sp.provider + ' (€/' + str(_("month net")) + ')',
            'data': sp_series,
            'borderColor': color,
            'backgroundColor': 'transparent',
            'borderWidth': 2.5,
            'spanGaps': True,
            'yAxisID': 'yNet'
        })

    # Build list of dynamic retirement markers per contract / statutory pension
    retirement_markers = []
    for sp in statutory_pensions:
        if sp.start_payout_date:
            sp_year = sp.start_payout_date.year
        elif sp.retirement_age and birth_date:
            sp_year = current_year + max(0, sp.retirement_age - (today.year - birth_date.year - ((today.month, today.day) < (birth_date.month, birth_date.day))))
        else:
            sp_year = retirement_year
        retirement_markers.append({
            'name': sp.provider,
            'year': sp_year
        })

    # Group snapshots by year and contract for private capital pensions only
    # (take the LATEST snapshot per contract per year, not summing all snapshots)
    private_pension_ids = {p.id for p in pensions if p.pension_type != 'statutory'}
    private_snapshots_by_year = {}
    for s in snapshots:  # snapshots are already sorted by date ascending
        if s.object_id not in private_pension_ids:
            continue
        y = s.date.year
        if y not in private_snapshots_by_year:
            private_snapshots_by_year[y] = {}
        if s.value is not None:
            private_snapshots_by_year[y][s.object_id] = s.value

    last_known_private_cap = {}

    # Build chart data series
    chart_years = []
    capital_series = []
    net_payout_series = []
    total_income_series = []
    target_series = []
    inflation_target_series = []
    expenses_series = []
    monthly_breakdown_by_year = {}

    for y in timeline_years:
        chart_years.append(str(y))
        target_series.append(float(target_monthly_payout))

        # Dynamic monthly expenses and total income according to active contracts/loans/costs in year y
        exp_val = calculate_expenses_for_year(y)
        inc_val, _details = calculate_income_for_year(y)

        # Inflation adjusted target monthly payout
        if y <= current_year:
            inf_target = target_monthly_payout
        else:
            years_inf = y - current_year
            inf_target = target_monthly_payout * ((Decimal('1.0') + inflation_rate) ** Decimal(str(years_inf)))

        inflation_target_series.append(float(inf_target.quantize(Decimal('0.01'))))
        expenses_series.append(float(exp_val.quantize(Decimal('0.01'))))
        total_income_series.append(float(inc_val.quantize(Decimal('0.01'))))

        # 1. Historical Snapshots (years < current_year) with per-contract carry-forward
        if y < current_year:
            for pid, p_val in private_snapshots_by_year.get(y, {}).items():
                last_known_private_cap[pid] = p_val
            total_hist_cap = sum(last_known_private_cap.values(), Decimal('0.00'))
            cap = float(total_hist_cap.quantize(Decimal('0.01'))) if total_hist_cap > 0 else None
        else: # y >= current_year
            # Private Capital Projection (accumulates contributions and continues tracking total capital wealth)
            if y == current_year:
                cap_val = total_capital_value
            else:
                prev_cap_val = capital_series[-1] if (capital_series and capital_series[-1] is not None) else None
                prev_cap = Decimal(str(prev_cap_val)) if prev_cap_val is not None else total_capital_value

                # Apply annual growth rate (compound interest) per private pension contract on remaining capital
                # If specific growth_rate is set on contract, use it; otherwise fallback to profile default or 0.0
                weighted_growth = Decimal('0.00')
                total_cap_weight = Decimal('0.00')
                for p in pensions:
                    if p.pension_type != 'statutory' and p.current_value and p.current_value > 0:
                        g_rate = p.growth_rate if p.growth_rate is not None else Decimal('0.00')
                        weighted_growth += p.current_value * (g_rate / Decimal('100.0'))
                        total_cap_weight += p.current_value
                
                avg_growth_rate = (weighted_growth / total_cap_weight) if total_cap_weight > 0 else Decimal('0.00')
                capital_with_growth = prev_cap * (Decimal('1.0') + avg_growth_rate)

                annual_contrib = sum([(p.monthly_contribution or Decimal('0.00')) * Decimal('12.0') for p in pensions if p.pension_type != 'statutory' and (not p.contribution_end_date or p.contribution_end_date.year >= y)])
                
                # Only deduct ongoing monthly living expenses payouts if specified
                annual_payout = Decimal('0.00')
                for p in pensions:
                    if p.pension_type != 'statutory':
                        p_start_year = p.start_payout_date.year if p.start_payout_date else retirement_year
                        if p.expected_payout_at_retirement and p.expected_payout_at_retirement > 0:
                            if y >= p_start_year:
                                annual_payout += p.expected_payout_at_retirement * Decimal('12.0')

                cap_val = max(Decimal('0.00'), capital_with_growth + annual_contrib - annual_payout)
            cap = float(cap_val.quantize(Decimal('0.01')))

        # Monthly Net Payout Timeline & Breakdown per contract (all years incl. historical snapshots & check_date)
        check_date_y = datetime.date(y, 7, 1) if y != current_year else today
        yearly_projected_net = Decimal('0.00')
        year_breakdown = {}
        for p in pensions:
            p_payout = resolve_pension_payout_for_year(p, y, check_date_y)
            p_payout_val = float(p_payout.quantize(Decimal('0.01')))
            if p_payout > 0:
                yearly_projected_net += p_payout
            year_breakdown[p.provider] = p_payout_val

        monthly_breakdown_by_year[str(y)] = year_breakdown
        net_payout_series.append(float(yearly_projected_net.quantize(Decimal('0.01'))))
        capital_series.append(cap)

    # Dashboard colors
    dashboard_config = profile.dashboard_config or {}
    summary_layout = dashboard_config.get('summary_layout', [])
    summary_colors = {item['id']: item for item in summary_layout if isinstance(item, dict) and 'id' in item}
    def _valid_card_color(val, default):
        return val if val and val not in ('var(--app-card-bg)', 'var(--bs-body-bg)') else default

    statutory_color = _valid_card_color(summary_colors.get('current_pension_payout', {}).get('bg_color'), '#fd7e14')
    private_color = _valid_card_color(summary_colors.get('total_pensions', {}).get('bg_color'), '#0dcaf0')
    target_color = _valid_card_color(summary_colors.get('expected_payout', {}).get('bg_color'), '#6f42c1')

    pensions_json = []
    for p in pensions:
        pensions_json.append({
            'id': p.id,
            'provider': p.provider,
            'pension_type': p.pension_type,
            'pension_type_display': str(p.get_pension_type_display()),
            'owner_role': getattr(p, 'owner_role', 'primary'),
            'owner_role_display': str(p.get_owner_role_display()) if hasattr(p, 'get_owner_role_display') else '',
            'payout_type': getattr(p, 'payout_type', 'monthly'),
            'payout_type_display': str(p.get_payout_type_display()),
            'pension_points': float(p.pension_points) if p.pension_points is not None else None,
            'point_value': float(p.point_value) if p.point_value is not None else None,
            'gross_payout_amount': float(p.gross_payout_amount) if p.gross_payout_amount is not None else None,
            'social_deduction_rate': float(p.social_deduction_rate) if p.social_deduction_rate is not None else 11.5,
            'disability_pension_net': float(p.disability_pension_net) if p.disability_pension_net is not None else None,
            'expected_payout_at_retirement': float(p.expected_payout_at_retirement) if p.expected_payout_at_retirement is not None else None,
            'death_benefit': float(p.death_benefit) if getattr(p, 'death_benefit', None) is not None else None,
            'retirement_age': p.retirement_age,
            'target_pension_payout': float(p.target_pension_payout) if p.target_pension_payout is not None else None,
            'current_value': float(p.current_value) if p.current_value is not None else 0.0,
            'monthly_contribution': float(p.monthly_contribution) if p.monthly_contribution is not None else 0.0,
            'growth_rate': float(p.growth_rate) if p.growth_rate is not None else 0.0,
            'start_payout_date': p.start_payout_date.strftime('%Y-%m-%d') if p.start_payout_date else '',
            'contribution_end_date': p.contribution_end_date.strftime('%Y-%m-%d') if p.contribution_end_date else '',
            'is_indexed': p.is_indexed,
            'notes': p.notes or ''
        })

    snapshots_list = []
    for s in snapshots:
        snapshots_list.append({
            'id': s.id,
            'pension_id': s.object_id,
            'date': s.date.strftime('%d.%m.%Y'),
            'value': float(s.value) if s.value is not None else 0.0,
            'pension_points': float(s.pension_points) if s.pension_points is not None else None,
            'point_value': float(s.point_value) if s.point_value is not None else None,
            'expected_payout_net': float(s.expected_payout_net) if s.expected_payout_net is not None else None,
            'disability_pension_net': float(s.disability_pension_net) if s.disability_pension_net is not None else None,
            'notes': s.notes or ''
        })

    insurances = InsurancePolicy.objects.filter(user=request.user).select_related('linked_cash_flow')
    insurances_json = []
    for ins in insurances:
        insurances_json.append({
            'id': ins.id,
            'name': ins.name,
            'insurance_type': ins.insurance_type,
            'insurance_type_display': str(ins.get_insurance_type_display()),
            'provider': ins.provider or '',
            'insured_person': ins.insured_person,
            'insured_person_display': str(ins.get_insured_person_display()),
            'premium_amount': float(ins.premium_amount or 0),
            'payment_frequency': ins.payment_frequency,
            'payment_frequency_display': str(ins.get_payment_frequency_display()),
            'monthly_premium_amount': float(ins.monthly_premium_amount or 0),
            'coverage_lump_sum': float(ins.coverage_lump_sum or 0),
            'coverage_monthly_payout': float(ins.coverage_monthly_payout or 0),
            'waiting_period_months': ins.waiting_period_months or 0,
            'payout_duration_months': ins.payout_duration_months or 0,
            'linked_cash_flow': ins.linked_cash_flow_id,
            'linked_cash_flow_name': ins.linked_cash_flow.name if ins.linked_cash_flow else '',
            'include_in_cashflow': ins.include_in_cashflow,
            'is_active': ins.is_active,
            'start_date': ins.start_date.strftime('%Y-%m-%d') if ins.start_date else '',
            'end_date': ins.end_date.strftime('%Y-%m-%d') if ins.end_date else '',
            'notes': ins.notes or '',
        })

    selected_situation = request.GET.get('situation')
    protection_audit = calculate_protection_audit(
        request.user,
        situation_override=selected_situation,
        life_stage=life_stage,
    )
    checklist_items = protection_audit.get('checklist', [])
    relevant_checks = [c for c in checklist_items if c.get('status') != 'not_applicable']
    ok_checks = [c for c in relevant_checks if c.get('status') == 'ok']
    gap_checks = [c for c in relevant_checks if c.get('status') == 'gap']
    high_gap_checks = [c for c in gap_checks if c.get('priority') == 'high']
    audit_overview = {
        'ok_count': len(ok_checks),
        'gap_count': len(gap_checks),
        'high_gap_count': len(high_gap_checks),
        'relevant_count': len(relevant_checks),
        'total_count': len(checklist_items),
        'active_policies_count': sum(1 for ins in insurances if ins.is_active),
    }

    from .services_benefits import calculate_elterngeld_and_benefits
    benefits_audit = calculate_elterngeld_and_benefits(request.user)

    context = {
        'pensions': pensions,
        'pensions_json': json.dumps(pensions_json),
        'snapshots_json': json.dumps(snapshots_list),
        'insurances': insurances,
        'insurances_json': json.dumps(insurances_json),
        'protection_audit': protection_audit,
        'benefits_audit': benefits_audit,
        'situation_choices': UserProfile.HOUSEHOLD_SITUATION_CHOICES,
        'audit_overview': audit_overview,
        'insurance_form': InsurancePolicyForm(user=request.user),
        'life_stage': life_stage,
        **get_document_modal_context(request.user),
        'domain_documents': get_documents_data(request.user, domains=['insurance', 'pension']),
        'domain_documents_json': json.dumps(get_documents_data(request.user, domains=['insurance', 'pension'])['serialized_documents']),
        'user_current_age': user_current_age,
        'total_statutory_points': total_statutory_points,
        'statutory_monthly_net': statutory_monthly_net,
        'statutory_current_monthly_payout': statutory_current_monthly_payout,
        'private_monthly_net': private_monthly_net,
        'private_current_monthly_payout': private_current_monthly_payout,
        'current_total_monthly_payout': current_total_monthly_payout,
        'total_monthly_net': total_monthly_net,
        'total_capital_value': total_capital_value,
        'target_monthly_payout': target_monthly_payout,
        'target_monthly_payout_inflated': target_monthly_payout_inflated,
        'monthly_expenses_today': monthly_expenses_today,
        'monthly_expenses_at_retirement': monthly_expenses_at_retirement,
        'current_net_surplus': current_net_surplus,
        'current_net_surplus_abs': abs(current_net_surplus),
        'pension_gap': pension_gap,
        'pension_gap_abs': abs(pension_gap),
        'current_pension_gap': current_pension_gap,
        'current_pension_gap_abs': abs(current_pension_gap),
        'future_pension_gap': future_pension_gap,
        'future_pension_gap_abs': abs(future_pension_gap),
        'retirement_age': retirement_age,
        'retirement_year': retirement_year,
        'retirement_markers_json': json.dumps(retirement_markers),
        'chart_years_json': json.dumps(chart_years),
        'capital_series_json': json.dumps(capital_series),
        'statutory_datasets_json': json.dumps(statutory_datasets),
        'net_payout_series_json': json.dumps(net_payout_series),
        'monthly_breakdown_json': json.dumps(monthly_breakdown_by_year),
        'target_series_json': json.dumps(target_series),
        'inflation_target_series_json': json.dumps(inflation_target_series),
        'expenses_series_json': json.dumps(expenses_series),
        'total_income_series_json': json.dumps(total_income_series),
        'monthly_income_today': monthly_income_today,
        'monthly_income_at_retirement': monthly_income_at_retirement,
        'income_today_details': income_today_details,
        'income_retirement_details': income_retirement_details,
        'trans_labels_json': json.dumps({
            'projected_net': str(_("Projected Monthly Net Payout")),
            'total_income': str(_("Projected Total Income")),
            'target_today': str(_("Target Payout (Today's Purchasing Power)")),
            'target_inflation': str(_("Target Payout (Inflation Adjusted)")),
            'monthly_expenses': str(_("Monthly Expenses (Inflation Adjusted)")),
            'retirement': str(_("Retirement")),
            'private_capital': str(_("Private Capital Value"))
        }),
        'statutory_color': statutory_color,
        'private_color': private_color,
        'target_color': target_color,
        'form': PensionForm(),
    }
    return render(request, 'finance/pension_plan.html', context)


@login_required
def pension_save(request, pk=None):
    user = request.user
    instance = get_object_or_404(Pension, id=pk, user=user) if pk else None

    if request.method == 'POST':
        form = PensionForm(request.POST, instance=instance)
        if form.is_valid():
            pension = form.save(commit=False)
            pension.user = user

            # Optional snapshot date passed in request
            statement_date_str = request.POST.get('statement_date') or request.POST.get('date')
            from django.contrib.contenttypes.models import ContentType
            from .models import AssetSnapshot
            ct_pension = ContentType.objects.get_for_model(Pension)

            if statement_date_str:
                try:
                    s_date = datetime.datetime.strptime(statement_date_str, '%Y-%m-%d').date()
                    existing_snaps = AssetSnapshot.objects.filter(user=user, content_type=ct_pension, object_id=pension.id) if pension.id else []
                    latest_snap_date = existing_snaps.order_by('-date').values_list('date', flat=True).first() if existing_snaps else None

                    # If date is older than latest snapshot, do not overwrite main pension values
                    if latest_snap_date and s_date < latest_snap_date and instance:
                        # Restore previous contract values for main pension
                        pension.pension_points = instance.pension_points
                        pension.point_value = instance.point_value
                        pension.current_value = instance.current_value
                        pension.expected_payout_at_retirement = instance.expected_payout_at_retirement

                    pension.save()

                    # Record or update snapshot for this date
                    edit_snap_id = request.POST.get('edit_snapshot_id')
                    snap_val = pension.current_value if pension.pension_type != 'statutory' else (pension.expected_payout_at_retirement or Decimal('0.00'))
                    
                    if edit_snap_id:
                        snap_obj = AssetSnapshot.objects.filter(id=edit_snap_id, user=user, content_type=ct_pension, object_id=pension.id).first()
                        if snap_obj:
                            snap_obj.date = s_date
                            snap_obj.value = snap_val
                            snap_obj.pension_points = pension.pension_points
                            snap_obj.point_value = pension.point_value
                            snap_obj.expected_payout_net = pension.expected_payout_at_retirement
                            snap_obj.disability_pension_net = pension.disability_pension_net
                            if pension.notes:
                                snap_obj.notes = pension.notes
                            snap_obj.save()
                        else:
                            AssetSnapshot.objects.update_or_create(
                                user=user,
                                content_type=ct_pension,
                                object_id=pension.id,
                                date=s_date,
                                defaults={
                                    'value': snap_val,
                                    'pension_points': pension.pension_points,
                                    'point_value': pension.point_value,
                                    'expected_payout_net': pension.expected_payout_at_retirement,
                                    'disability_pension_net': pension.disability_pension_net,
                                    'notes': pension.notes or f"Standmitteilung {s_date.strftime('%d.%m.%Y')}"
                                }
                            )
                    else:
                        AssetSnapshot.objects.update_or_create(
                            user=user,
                            content_type=ct_pension,
                            object_id=pension.id,
                            date=s_date,
                            defaults={
                                'value': snap_val,
                                'pension_points': pension.pension_points,
                                'point_value': pension.point_value,
                                'expected_payout_net': pension.expected_payout_at_retirement,
                                'disability_pension_net': pension.disability_pension_net,
                                'notes': pension.notes or f"Standmitteilung {s_date.strftime('%d.%m.%Y')}"
                            }
                        )
                except Exception as ex:
                    pension.save()
            else:
                pension.save()

            messages.success(request, _('Pension entry saved successfully.'))
        else:
            messages.error(request, _('Error saving pension entry. Please check your inputs.'))
    tab = request.POST.get('current_tab') or request.GET.get('tab') or 'pensions'
    return redirect(f"{reverse('finance:pension_plan')}?tab={tab}")


@login_required
def pension_delete(request, pk):
    user = request.user
    pension = get_object_or_404(Pension, id=pk, user=user)
    if request.method == 'POST':
        pension.delete()
        messages.success(request, _('Pension entry deleted.'))
    tab = request.POST.get('current_tab') or request.GET.get('tab') or 'pensions'
    return redirect(f"{reverse('finance:pension_plan')}?tab={tab}")


@login_required
def pension_snapshot_save(request):
    if request.method == 'POST':
        user = request.user
        pension_id = request.POST.get('pension_id')
        snapshot_date_str = request.POST.get('date')
        points_str = request.POST.get('pension_points')
        point_val_str = request.POST.get('point_value')
        value_str = request.POST.get('value')
        net_str = request.POST.get('expected_payout_net')
        notes = request.POST.get('notes', '')

        pension = get_object_or_404(Pension, id=pension_id, user=user)
        from django.contrib.contenttypes.models import ContentType
        from .models import AssetSnapshot

        try:
            snap_date = datetime.datetime.strptime(snapshot_date_str, '%Y-%m-%d').date()
            pts = Decimal(points_str) if points_str else None
            pt_val = Decimal(point_val_str) if point_val_str else None
            exp_net = Decimal(net_str) if net_str else (pts * pt_val * Decimal('0.885') if pts and pt_val else None)
            val = Decimal(value_str) if value_str else (exp_net if exp_net else Decimal('0.00'))

            AssetSnapshot.objects.update_or_create(
                user=user,
                content_type=ContentType.objects.get_for_model(Pension),
                object_id=pension.id,
                date=snap_date,
                defaults={
                    'value': val,
                    'pension_points': pts,
                    'point_value': pt_val,
                    'expected_payout_net': exp_net,
                    'notes': notes
                }
            )
            messages.success(request, _('Historical snapshot saved successfully.'))
        except Exception as e:
            messages.error(request, f"{_('Error saving snapshot')}: {str(e)}")

    return redirect('finance:pension_plan')


@login_required
def pension_snapshot_delete(request, pk):
    snapshot = get_object_or_404(AssetSnapshot, id=pk, user=request.user)
    edit_pension_id = request.GET.get('edit_pension_id')
    snapshot.delete()
    messages.success(request, _('Snapshot deleted successfully.'))
    if edit_pension_id:
        return redirect(f"{reverse('finance:pension_plan')}?edit_pension_id={edit_pension_id}")
    return redirect('finance:pension_plan')


@login_required
def insurance_save(request, pk=None):
    instance = get_object_or_404(InsurancePolicy, id=pk, user=request.user) if pk else None
    if request.method == 'POST':
        form = InsurancePolicyForm(request.POST, instance=instance, user=request.user)
        if form.is_valid():
            policy = form.save(commit=False)
            policy.user = request.user
            policy.save()
            messages.success(request, _('Versicherungspolice erfolgreich gespeichert.'))
        else:
            for field, errors in form.errors.items():
                for err in errors:
                    messages.error(request, f"{field}: {err}")
    tab = request.POST.get('current_tab') or request.GET.get('tab') or 'insurances'
    return redirect(f"{reverse('finance:pension_plan')}?tab={tab}")


@login_required
def insurance_delete(request, pk):
    policy = get_object_or_404(InsurancePolicy, id=pk, user=request.user)
    if request.method == 'POST':
        policy.delete()
        messages.success(request, _('Versicherungspolice gelöscht.'))
    tab = request.POST.get('current_tab') or request.GET.get('tab') or 'insurances'
    return redirect(f"{reverse('finance:pension_plan')}?tab={tab}")


# ==============================================================================
# REAL ESTATE & LOANS (IMMOBILIEN & KREDITE) MODULE
# ==============================================================================
from .models import RealEstate, Loan, LoanExtraRepayment, PropertyComponent, Document
from .forms import RealEstateForm, LoanForm, LoanExtraRepaymentForm, PropertyComponentForm, DocumentForm
from .services_realestate import get_real_estate_overview, calculate_loan_schedule
from .services_documents import (
    extract_document_text,
    extract_pdf_text,
    get_document_modal_context,
    get_documents_data,
    render_document_preview_data,
    search_all_user_data,
    serialize_document,
)

@login_required
def real_estate_loans_view(request):
    user = request.user
    profile = user.profile
    overview = get_real_estate_overview(user)
    
    # Extract configurable card colors from user profile dashboard config
    dashboard_config = profile.dashboard_config or {}
    summary_layout = dashboard_config.get('summary_layout', [])
    summary_colors = {}
    for item in summary_layout:
        if isinstance(item, dict) and 'id' in item:
            summary_colors[item['id']] = {
                'bg_color': item.get('bg_color', ''),
                'text_color': item.get('text_color', '')
            }

    card_colors = {
        'real_estate_bg': summary_colors.get('total_real_estate', {}).get('bg_color') or '#20c997',
        'real_estate_text': summary_colors.get('total_real_estate', {}).get('text_color') or '#ffffff',
        'property_bg': summary_colors.get('total_real_estate', {}).get('bg_color') or '#20c997',
        'property_text': summary_colors.get('total_real_estate', {}).get('text_color') or '#ffffff',
        'debt_bg': summary_colors.get('total_debts', {}).get('bg_color') or '#746d6d',
        'debt_text': summary_colors.get('total_debts', {}).get('text_color') or '#ffffff',
        'equity_bg': summary_colors.get('total_combined_assets', {}).get('bg_color') or '#0d6efd',
        'equity_text': summary_colors.get('total_combined_assets', {}).get('text_color') or '#ffffff',
        'cashflow_bg': summary_colors.get('monthly_income', {}).get('bg_color') or '#198754',
        'cashflow_text': summary_colors.get('monthly_income', {}).get('text_color') or '#ffffff',
    }

    re_form = RealEstateForm()
    loan_form = LoanForm(user=user)
    extra_repayment_form = LoanExtraRepaymentForm(user=user)
    component_form = PropertyComponentForm(user=user)
    document_form = DocumentForm(user=user)
    
    import json
    calendar_chart_json = json.dumps({
        'labels': overview['cashflow_calendar']['chart_labels'],
        'rent': overview['cashflow_calendar']['chart_rent'],
        'expenses': overview['cashflow_calendar']['chart_expenses'],
        'cumulative': overview['cashflow_calendar']['chart_cumulative'],
    })

    # 1. Loans Table JSON
    loans_table_data = []
    for item in overview['all_loans']:
        l = item['loan']
        det = item['details']
        loans_table_data.append({
            'id': l.id,
            'name': l.name or '',
            'provider': l.provider or '',
            'account_number': l.account_number or '',
            'loan_type': l.loan_type,
            'loan_type_display': str(l.get_loan_type_display()),
            'real_estate_id': l.real_estate_id,
            'real_estate_name': l.real_estate.name if l.real_estate else '',
            'nominal_amount': float(l.nominal_amount or 0),
            'interest_rate': float(l.interest_rate or 0),
            'effective_interest_rate': float(l.effective_interest_rate) if l.effective_interest_rate is not None else None,
            'initial_repayment_rate': float(l.initial_repayment_rate) if l.initial_repayment_rate is not None else None,
            'calculated_initial_repayment': float(det.get('calculated_initial_repayment') or 0),
            'special_repayment_rate': float(l.special_repayment_rate or 0),
            'monthly_installment': float(l.monthly_installment or 0),
            'current_balance': float(det.get('current_balance') or 0),
            'current_interest_portion': float(det.get('current_interest_portion') or 0),
            'current_principal_portion': float(det.get('current_principal_portion') or 0),
            'interest_lock_end': l.interest_lock_end.strftime('%Y-%m-%d') if l.interest_lock_end else '',
            'interest_lock_end_display': l.interest_lock_end.strftime('%d.%m.%Y') if l.interest_lock_end else '',
            'lock_status': det.get('lock_status', ''),
            'lock_months_left': det.get('lock_months_left'),
            'total_interest_projected': float(det.get('total_interest_projected') or 0),
            'payoff_date': det.get('payoff_date').strftime('%m.%Y') if det.get('payoff_date') else '',
            'balance_at_lock_end': float(det.get('balance_at_lock_end') or 0),
            'start_date': l.start_date.strftime('%Y-%m-%d') if l.start_date else '',
            'end_date': l.end_date.strftime('%Y-%m-%d') if l.end_date else '',
            'allows_extra_repayment': bool(l.allows_extra_repayment),
            'notes': l.notes or '',
        })

    # 2. Components Table JSON
    components_table_data = []
    for c in overview['components_roadmap']['all_components']:
        obj = c['obj']
        components_table_data.append({
            'id': obj.id,
            'real_estate_id': obj.real_estate_id,
            'real_estate_name': obj.real_estate.name if obj.real_estate else '',
            'component_type': obj.component_type,
            'component_type_display': str(obj.get_component_type_display()),
            'name': obj.name or '',
            'installation_year': int(obj.installation_year or 0),
            'expected_lifespan': int(obj.expected_lifespan or 0),
            'remaining_years': int(c.get('remaining_years', 0)),
            'replacement_year': int(c.get('replacement_year', 0)),
            'cost': float(c.get('cost') or 0),
            'estimated_cost': str(obj.estimated_cost or ''),
            'condition': obj.condition,
            'condition_display': str(obj.get_condition_display()),
            'notes': obj.notes or '',
        })

    # 3. Calendar Table JSON
    calendar_table_data = []
    for m in overview['cashflow_calendar']['months']:
        calendar_table_data.append({
            'month_num': m['month_num'],
            'month_name': m['month_name'],
            'total_items_count': m['total_items_count'],
            'events': [{
                'title': ev.get('title', ''),
                'badge_class': ev.get('badge_class', ''),
                'icon': ev.get('icon', '')
            } for ev in m.get('events', [])],
            'rental_income': float(m['rental_income']),
            'debt_service': float(m['debt_service']),
            'maintenance': float(m['maintenance']),
            'ancillary': float(m['ancillary']),
            'total_expenses': float(m['total_expenses']),
            'net_cashflow': float(m['net_cashflow']),
            'cumulative_cashflow': float(m['cumulative_cashflow']),
            'items_inflow': [{
                'title': item.get('title', ''),
                'property_name': item.get('property_name', ''),
                'amount': float(item.get('amount', 0))
            } for item in m.get('items_inflow', [])],
            'items_outflow': [{
                'title': item.get('title', ''),
                'property_name': item.get('property_name', ''),
                'category': item.get('category', ''),
                'amount': float(item.get('amount', 0))
            } for item in m.get('items_outflow', [])],
        })

    # 4. Tax (Anlage V) Table JSON
    tax_table_data = []
    for p in overview['properties']:
        re_obj = p['real_estate']
        tax = p.get('tax_metrics', {})
        tax_table_data.append({
            'id': re_obj.id,
            'name': re_obj.name,
            'is_rental': bool(tax.get('is_rental', False)),
            'annual_rental_income': float(tax.get('annual_rental_income', 0)),
            'annual_afa': float(tax.get('annual_afa', 0)),
            'annual_interest': float(tax.get('annual_interest', 0)),
            'operating_costs': float(tax.get('annual_regular_costs', 0)) + float(tax.get('annual_invoice_costs', 0)),
            'total_werbungskosten': float(tax.get('total_werbungskosten', 0)),
            'taxable_result': float(tax.get('taxable_result', 0)),
        })

    # 5. Documents Table JSON
    documents_table_data = [
        serialize_document(doc) for doc in overview['documents_data']['documents']
    ]

    from .services_tax import calculate_holistic_tax_cockpit
    tax_cockpit = calculate_holistic_tax_cockpit(user, portfolio_tax_vv=overview.get('portfolio_tax'))
    if overview.get('portfolio_tax') and tax_cockpit.get('calibrated_marginal_rate'):
        cal_rate = Decimal(str(tax_cockpit['calibrated_marginal_rate'])) / Decimal('100.0')
        vv_res = overview['portfolio_tax'].get('total_taxable_result_vv', Decimal('0.00'))
        overview['portfolio_tax']['estimated_tax_impact'] = (abs(vv_res) * cal_rate).quantize(Decimal('0.01'))
        overview['portfolio_tax']['calibrated_marginal_rate'] = tax_cockpit['calibrated_marginal_rate']

    context = {
        'overview': overview,
        'tax_cockpit': tax_cockpit,
        'tax_cockpit_chart_json': json.dumps(tax_cockpit['chart_json']),
        'calendar_chart_json': calendar_chart_json,
        'loans_json': json.dumps(loans_table_data),
        'components_json': json.dumps(components_table_data),
        'calendar_json': json.dumps(calendar_table_data),
        'tax_table_json': json.dumps(tax_table_data),
        'documents_json': json.dumps(documents_table_data),
        'card_colors': card_colors,
        're_form': re_form,
        'loan_form': loan_form,
        'extra_repayment_form': extra_repayment_form,
        'component_form': component_form,
        **get_document_modal_context(user),
    }
    return render(request, 'finance/real_estate_loans.html', context)


@login_required
@require_POST
def tax_parse_pdf_api(request):
    from .services_tax import parse_tax_assessment_pdf
    pdf_file = request.FILES.get('pdf_file')
    if not pdf_file:
        return JsonResponse({'ok': False, 'message': _('Bitte eine PDF-Datei auswählen.')}, status=400)
    res = parse_tax_assessment_pdf(pdf_file, filename=pdf_file.name)
    return JsonResponse(res)


@login_required
@require_POST
def tax_assessment_save(request, pk=None):
    from decimal import InvalidOperation
    from .models import TaxAssessment

    def _dec(field_name):
        raw = (request.POST.get(field_name) or '0').replace(',', '.').strip()
        try:
            return Decimal(raw).quantize(Decimal('0.01'))
        except (InvalidOperation, ValueError):
            return Decimal('0.00')

    try:
        year = int(request.POST.get('year') or timezone.localdate().year - 1)
    except ValueError:
        year = timezone.localdate().year - 1

    assessment_type = request.POST.get('assessment_type')
    if assessment_type not in {'single', 'splitting'}:
        assessment_type = 'splitting'

    gross_income = _dec('gross_income')
    deductible_expenses = _dec('deductible_expenses')
    rental_income_taxable = _dec('rental_income_taxable')
    taxable_income_zve = _dec('taxable_income_zve')
    assessed_tax_total = _dec('assessed_tax_total')
    prepaid_tax = _dec('prepaid_tax')
    refund_raw = (request.POST.get('refund_or_payment') or '').strip()
    if refund_raw:
        refund_or_payment = _dec('refund_or_payment')
    else:
        refund_or_payment = (prepaid_tax - assessed_tax_total).quantize(Decimal('0.01'))

    if deductible_expenses <= 0 and gross_income > taxable_income_zve > 0:
        deductible_expenses = (gross_income - taxable_income_zve).quantize(Decimal('0.01'))

    notes = (request.POST.get('notes') or '').strip()

    # Optional PDF upload -> store in Document Vault & link
    uploaded_pdf = request.FILES.get('pdf_file')
    linked_doc = None
    linked_doc_id = request.POST.get('linked_document_id')
    if linked_doc_id:
        linked_doc = Document.objects.filter(user=request.user, id=linked_doc_id).first()

    if uploaded_pdf:
        ext_text = extract_document_text(uploaded_pdf, filename=uploaded_pdf.name)
        linked_doc = Document.objects.create(
            user=request.user,
            domain='general',
            category='tax_statement',
            title=f"Einkommensteuerbescheid {year}",
            file=uploaded_pdf,
            date=datetime.date(year, 12, 31),
            amount=assessed_tax_total,
            notes=notes,
            extracted_text=ext_text,
        )

    if pk:
        obj = get_object_or_404(TaxAssessment, id=pk, user=request.user)
        obj.year = year
    else:
        obj, _created = TaxAssessment.objects.get_or_create(user=request.user, year=year)

    obj.assessment_type = assessment_type
    obj.gross_income = gross_income
    obj.deductible_expenses = deductible_expenses
    obj.rental_income_taxable = rental_income_taxable
    obj.taxable_income_zve = taxable_income_zve
    obj.assessed_tax_total = assessed_tax_total
    obj.prepaid_tax = prepaid_tax
    obj.refund_or_payment = refund_or_payment
    obj.notes = notes
    if linked_doc:
        obj.linked_document = linked_doc
    obj.save()

    messages.success(request, _(f"Steuerbescheid {year} gespeichert. Zukunfts-Prognose wurde automatisch neu kalibriert."))
    return redirect(f"{reverse('finance:real_estate_loans')}?tab=tax-docs")


@login_required
@require_POST
def tax_assessment_delete(request, pk):
    from .models import TaxAssessment
    obj = get_object_or_404(TaxAssessment, id=pk, user=request.user)
    yr = obj.year
    obj.delete()
    messages.success(request, _(f"Steuerbescheid {yr} gelöscht."))
    return redirect(f"{reverse('finance:real_estate_loans')}?tab=tax-docs")


@login_required
@require_POST
def tax_settings_save(request):
    from decimal import InvalidOperation
    profile = request.user.profile

    def _opt_dec(field_name):
        raw = (request.POST.get(field_name) or '').replace(',', '.').strip()
        if not raw:
            return None
        try:
            return Decimal(raw).quantize(Decimal('0.01'))
        except (InvalidOperation, ValueError):
            return None

    mode = request.POST.get('tax_assessment_mode')
    if mode in {'auto', 'single', 'splitting'}:
        profile.tax_assessment_mode = mode
    church = _opt_dec('church_tax_rate')
    profile.church_tax_rate = church if church is not None else Decimal('0.00')
    profile.annual_gross_income_p1 = _opt_dec('annual_gross_income_p1')
    profile.annual_gross_income_p2 = _opt_dec('annual_gross_income_p2')
    profile.typical_annual_deductions = _opt_dec('typical_annual_deductions')
    profile.save(update_fields=[
        'tax_assessment_mode',
        'church_tax_rate',
        'annual_gross_income_p1',
        'annual_gross_income_p2',
        'typical_annual_deductions',
    ])
    messages.success(request, _("Steuer-Stammdaten & Prognose-Parameter aktualisiert."))
    return redirect(f"{reverse('finance:real_estate_loans')}?tab=tax-docs")


@login_required
def real_estate_save(request, pk=None):
    user = request.user
    instance = get_object_or_404(RealEstate, pk=pk, user=user) if pk else None
    
    if request.method == 'POST':
        form = RealEstateForm(request.POST, instance=instance)
        if form.is_valid():
            obj = form.save(commit=False)
            obj.user = user
            obj.save()
            messages.success(request, _('Real estate saved successfully.') if pk else _('Real estate added successfully.'))
        else:
            messages.error(request, f"{_('Error saving')}: {form.errors.as_text()}")
            
    tab = request.POST.get('current_tab') or request.GET.get('tab') or 'properties'
    return redirect(f"{reverse('finance:real_estate_loans')}?tab={tab}")


@login_required
def real_estate_delete(request, pk):
    obj = get_object_or_404(RealEstate, pk=pk, user=request.user)
    name = obj.name
    obj.delete()
    messages.success(request, f"{_('Real estate')} '{name}' {_('was deleted.')}")
    tab = request.POST.get('current_tab') or request.GET.get('tab') or 'properties'
    return redirect(f"{reverse('finance:real_estate_loans')}?tab={tab}")


@login_required
def loan_save(request, pk=None):
    user = request.user
    instance = get_object_or_404(Loan, pk=pk, user=user) if pk else None
    
    if request.method == 'POST':
        form = LoanForm(request.POST, instance=instance, user=user)
        if form.is_valid():
            obj = form.save(commit=False)
            obj.user = user
            obj.save()
            messages.success(request, _('Loan saved successfully.') if pk else _('Loan added successfully.'))
        else:
            messages.error(request, f"{_('Error saving')}: {form.errors.as_text()}")
            
    tab = request.POST.get('current_tab') or request.GET.get('tab') or 'loans'
    return redirect(f"{reverse('finance:real_estate_loans')}?tab={tab}")


@login_required
def loan_delete(request, pk):
    obj = get_object_or_404(Loan, pk=pk, user=request.user)
    name = obj.name
    obj.delete()
    messages.success(request, f"{_('Loan')} '{name}' {_('was deleted.')}")
    tab = request.POST.get('current_tab') or request.GET.get('tab') or 'loans'
    return redirect(f"{reverse('finance:real_estate_loans')}?tab={tab}")


@login_required
def loan_extra_repayment_save(request):
    user = request.user
    if request.method == 'POST':
        form = LoanExtraRepaymentForm(request.POST, user=user)
        if form.is_valid():
            repayment = form.save()
            messages.success(request, _('Extra repayment recorded successfully.'))
        else:
            messages.error(request, f"{_('Error saving')}: {form.errors.as_text()}")
            
    tab = request.POST.get('current_tab') or request.GET.get('tab') or 'loans'
    return redirect(f"{reverse('finance:real_estate_loans')}?tab={tab}")


@login_required
def loan_extra_repayment_delete(request, pk):
    repayment = get_object_or_404(LoanExtraRepayment, pk=pk, loan__user=request.user)
    repayment.delete()
    messages.success(request, _('Extra repayment deleted successfully.'))
    tab = request.POST.get('current_tab') or request.GET.get('tab') or 'loans'
    return redirect(f"{reverse('finance:real_estate_loans')}?tab={tab}")


from django.http import JsonResponse
from .services_realestate import simulate_extra_repayment_savings

@login_required
def loan_amortization_schedule_api(request, pk):
    loan = get_object_or_404(Loan, pk=pk, user=request.user)
    details = calculate_loan_schedule(loan)
    
    annual_data = []
    for r in details['annual_schedule']:
        annual_data.append({
            'year': r['year'],
            'balance_start': float(r['balance_start']),
            'total_installment': float(r['total_installment']),
            'total_interest': float(r['total_interest']),
            'total_principal': float(r['total_principal']),
            'total_extra': float(r['total_extra']),
            'balance_end': float(r['balance_end']),
            'is_future': r['is_future'],
        })
        
    return JsonResponse({
        'loan_id': loan.id,
        'loan_name': loan.name,
        'nominal_amount': float(loan.nominal_amount),
        'interest_rate': float(loan.interest_rate),
        'payoff_date': details['payoff_date'].strftime('%d.%m.%Y') if details['payoff_date'] else None,
        'total_interest_projected': float(details['total_interest_projected']),
        'annual_schedule': annual_data,
    })


@login_required
def loan_simulate_extra_api(request, pk):
    loan = get_object_or_404(Loan, pk=pk, user=request.user)
    try:
        one_time = Decimal(str(request.GET.get('one_time') or request.POST.get('one_time') or '0'))
        annual = Decimal(str(request.GET.get('annual') or request.POST.get('annual') or '0'))
    except Exception:
        one_time = Decimal('0.00')
        annual = Decimal('0.00')
        
    res = simulate_extra_repayment_savings(loan, extra_one_time=one_time, extra_annual=annual)
    return JsonResponse({
        'loan_id': loan.id,
        'interest_saved': float(res['interest_saved']),
        'months_saved': res['months_saved'],
        'years_saved': res['years_saved'],
        'baseline_interest': float(res['baseline_interest']),
        'simulated_interest': float(res['simulated_interest']),
        'baseline_payoff': res['baseline_payoff'].strftime('%m.%Y') if res['baseline_payoff'] else None,
        'simulated_payoff': res['simulated_payoff'].strftime('%m.%Y') if res['simulated_payoff'] else None,
    })

@login_required
def property_component_save(request, pk=None):
    user = request.user
    instance = get_object_or_404(PropertyComponent, pk=pk, real_estate__user=user) if pk else None
    
    if request.method == 'POST':
        form = PropertyComponentForm(request.POST, instance=instance, user=user)
        if form.is_valid():
            comp = form.save()
            messages.success(request, _('Property component saved successfully.') if pk else _('Property component added successfully.'))
        else:
            messages.error(request, f"{_('Error saving')}: {form.errors.as_text()}")
            
    tab = request.POST.get('current_tab') or request.GET.get('tab') or 'renovation'
    return redirect(f"{reverse('finance:real_estate_loans')}?tab={tab}")


@login_required
def property_component_delete(request, pk):
    comp = get_object_or_404(PropertyComponent, pk=pk, real_estate__user=request.user)
    name = comp.name
    comp.delete()
    messages.success(request, f"{_('Property component')} '{name}' {_('was deleted.')}")
    tab = request.POST.get('current_tab') or request.GET.get('tab') or 'renovation'
    return redirect(f"{reverse('finance:real_estate_loans')}?tab={tab}")


def _safe_next_url(request, fallback):
    from django.utils.http import url_has_allowed_host_and_scheme
    next_url = request.POST.get('next') or request.GET.get('next') or ''
    if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        return next_url
    return fallback


@login_required
def documents_vault_view(request):
    user = request.user
    docs_data = get_documents_data(user)
    context = {
        'docs_data': docs_data,
        'documents_json': json.dumps(docs_data['serialized_documents']),
        'initial_domain': request.GET.get('domain', ''),
        **get_document_modal_context(user),
    }
    return render(request, 'finance/documents_vault.html', context)


@login_required
def global_search_view(request):
    user = request.user
    query = request.GET.get('q', '')
    scope = request.GET.get('scope', 'all')
    if scope not in {'all', 'documents', 'real_estate_loans', 'insurance_pensions', 'assets', 'cashflows'}:
        scope = 'all'
    search_data = search_all_user_data(user, query=query, scope=scope)
    context = {
        'search_data': search_data,
        'query': search_data['query'],
        'scope': scope,
        **get_document_modal_context(user),
    }
    return render(request, 'finance/global_search.html', context)


@login_required
def document_upload(request):
    user = request.user
    fallback = reverse('finance:documents_vault')
    if request.method == 'POST':
        form = DocumentForm(request.POST, request.FILES, user=user)
        if form.is_valid():
            doc = form.save(commit=False)
            doc.user = user
            uploaded = request.FILES.get('file')
            if uploaded:
                doc.extracted_text = extract_document_text(uploaded, filename=getattr(uploaded, 'name', ''))
            doc.save()
            if not doc.extracted_text and doc.file:
                try:
                    with doc.file.open('rb') as fh:
                        doc.extracted_text = extract_document_text(fh, filename=doc.filename)
                    if doc.extracted_text:
                        doc.save(update_fields=['extracted_text'])
                except Exception:
                    pass
            messages.success(request, _('Document uploaded successfully.'))
        else:
            messages.error(request, f"{_('Error uploading document')}: {form.errors.as_text()}")
    return redirect(_safe_next_url(request, fallback))


@login_required
def document_download(request, pk):
    import mimetypes
    from django.http import FileResponse, Http404
    doc = get_object_or_404(Document, pk=pk, user=request.user)
    if not doc.file:
        raise Http404()
    try:
        fh = doc.file.open('rb')
    except FileNotFoundError:
        raise Http404()
    content_type, _enc = mimetypes.guess_type(doc.filename)
    as_attachment = request.GET.get('download') == '1'
    return FileResponse(fh, as_attachment=as_attachment, filename=doc.filename, content_type=content_type or 'application/octet-stream')


@login_required
def document_preview_api(request, pk):
    from django.http import JsonResponse
    doc = get_object_or_404(Document, pk=pk, user=request.user)
    if request.GET.get("format") == "kit":
        try:
            from domain_kit.preview import render_document_preview
            fname = doc.filename or doc.title
            fobj = doc.file.open("rb") if doc.file else None
            try:
                res = render_document_preview(fobj, filename=fname, fallback_text=getattr(doc, "extracted_text", "") or "")
            finally:
                if fobj:
                    fobj.close()
            return JsonResponse({"status": "ok", "title": doc.title, "filename": fname, **res})
        except ImportError:
            pass
    data = render_document_preview_data(doc)
    return JsonResponse(data)


@login_required
def document_delete(request, pk):
    doc = get_object_or_404(Document, pk=pk, user=request.user)
    title = doc.title
    if doc.file:
        doc.file.delete(save=False)
    doc.delete()
    messages.success(request, f"{_('Document')} '{title}' {_('was deleted.')}")
    return redirect(_safe_next_url(request, reverse('finance:documents_vault')))


@login_required
def property_document_upload(request):
    if not request.POST.get('next'):
        request.POST = request.POST.copy()
        request.POST['next'] = f"{reverse('finance:real_estate_loans')}?tab=tax-docs"
    return document_upload(request)


@login_required
def property_document_delete(request, pk):
    if not request.GET.get('next') and not request.POST.get('next'):
        request.GET = request.GET.copy()
        request.GET['next'] = f"{reverse('finance:real_estate_loans')}?tab=tax-docs"
    return document_delete(request, pk)


# ==============================================================================
# ASSETS & ACCOUNTS OVERVIEW (VERMÖGEN & KONTEN)
# ==============================================================================

@login_required
def assets_overview_view(request):
    user = request.user
    profile = user.profile
    today = timezone.now().date()
    
    # Configurable colors from Profile / Dashboard
    dashboard_config = profile.dashboard_config or {}
    summary_layout = dashboard_config.get('summary_layout', [])
    summary_colors = {}
    for item in summary_layout:
        if isinstance(item, dict) and 'id' in item:
            summary_colors[item['id']] = {
                'bg_color': item.get('bg_color', ''),
                'text_color': item.get('text_color', '')
            }

    card_colors = {
        'cash_bg': summary_colors.get('current_assets', {}).get('bg_color') or '#0d6efd',
        'cash_text': summary_colors.get('current_assets', {}).get('text_color') or '#ffffff',
        'depot_bg': summary_colors.get('monthly_income', {}).get('bg_color') or '#198754',
        'depot_text': summary_colors.get('monthly_income', {}).get('text_color') or '#ffffff',
        'physical_bg': summary_colors.get('total_physical_assets', {}).get('bg_color') or '#8a2be2',
        'physical_text': summary_colors.get('total_physical_assets', {}).get('text_color') or '#ffffff',
        'total_bg': summary_colors.get('total_combined_assets', {}).get('bg_color') or '#ffc107',
        'total_text': summary_colors.get('total_combined_assets', {}).get('text_color') or '#212529',
    }

    # Query all assets & physical assets
    all_assets = list(Asset.objects.filter(user=user).order_by('asset_type', 'name'))
    all_physical = list(PhysicalAsset.objects.filter(user=user).order_by('name'))

    # Generic relation ContentType references
    ct_asset = ContentType.objects.get_for_model(Asset)
    ct_physical = ContentType.objects.get_for_model(PhysicalAsset)

    # Fetch snapshots for all assets & physical assets
    asset_ids = [a.id for a in all_assets]
    pa_ids = [pa.id for pa in all_physical]

    asset_snapshots = list(AssetSnapshot.objects.filter(
        user=user, content_type=ct_asset, object_id__in=asset_ids
    ).order_by('-date'))
    pa_snapshots = list(AssetSnapshot.objects.filter(
        user=user, content_type=ct_physical, object_id__in=pa_ids
    ).order_by('-date'))

    snapshots_by_asset = {}
    for s in asset_snapshots:
        snapshots_by_asset.setdefault(s.object_id, []).append({
            'id': s.id,
            'date': s.date.strftime('%Y-%m-%d'),
            'date_display': s.date.strftime('%d.%m.%Y'),
            'value': float(s.value),
            'notes': s.notes or ''
        })

    snapshots_by_pa = {}
    for s in pa_snapshots:
        snapshots_by_pa.setdefault(s.object_id, []).append({
            'id': s.id,
            'date': s.date.strftime('%Y-%m-%d'),
            'date_display': s.date.strftime('%d.%m.%Y'),
            'value': float(s.value),
            'notes': s.notes or ''
        })

    # Grouped datasets and totals
    total_cash = Decimal('0.00')
    total_depot = Decimal('0.00')
    total_crypto = Decimal('0.00')
    total_metals = Decimal('0.00')
    total_other = Decimal('0.00')
    emergency_fund_actual = Decimal('0.00')
    total_monthly_savings = Decimal('0.00')

    assets_json = []
    for a in all_assets:
        val = a.value or Decimal('0.00')
        sav = a.monthly_savings_amount or Decimal('0.00')
        total_monthly_savings += sav

        if a.is_emergency_fund:
            emergency_fund_actual += val

        if a.asset_type in ['cash', 'overnight']:
            total_cash += val
        elif a.asset_type == 'depot':
            total_depot += val
        elif a.asset_type == 'crypto':
            total_crypto += val
        elif a.asset_type == 'precious_metal':
            total_metals += val
        else:
            total_other += val

        # Performance & return since oldest snapshot
        snaps = snapshots_by_asset.get(a.id, [])
        first_val = snaps[-1]['value'] if snaps else float(val)
        change_abs = float(val) - first_val
        change_pct = (change_abs / first_val * 100.0) if first_val > 0 else 0.0

        teaser_active = bool(a.interest_teaser_rate is not None and a.interest_teaser_until and today <= a.interest_teaser_until)

        assets_json.append({
            'id': a.id,
            'name': a.name,
            'asset_type': a.asset_type,
            'asset_type_display': str(a.get_asset_type_display()),
            'institution': a.institution or '',
            'isin_ticker': a.isin_ticker or '',
            'value': float(val),
            'growth_rate': float(a.growth_rate or 0),
            'monthly_savings_amount': float(sav),
            'is_emergency_fund': bool(a.is_emergency_fund),
            'interest_teaser_rate': float(a.interest_teaser_rate) if a.interest_teaser_rate is not None else None,
            'interest_teaser_until': a.interest_teaser_until.strftime('%Y-%m-%d') if a.interest_teaser_until else '',
            'interest_teaser_until_display': a.interest_teaser_until.strftime('%d.%m.%Y') if a.interest_teaser_until else '',
            'teaser_active': teaser_active,
            'withdrawal_amount': float(a.withdrawal_amount or 0),
            'withdrawal_start_date': a.withdrawal_start_date.strftime('%Y-%m-%d') if a.withdrawal_start_date else '',
            'snapshots': snaps,
            'change_abs': change_abs,
            'change_pct': round(change_pct, 2)
        })

    # Physical assets
    total_physical = Decimal('0.00')
    total_physical_storage_costs = Decimal('0.00')
    physical_json = []
    for pa in all_physical:
        val = pa.value or Decimal('0.00')
        if not pa.is_sold:
            total_physical += val
        total_physical_storage_costs += (pa.storage_costs_monthly or Decimal('0.00'))
        
        snaps = snapshots_by_pa.get(pa.id, [])
        first_val = snaps[-1]['value'] if snaps else float(val)
        change_abs = float(val) - first_val
        change_pct = (change_abs / first_val * 100.0) if first_val > 0 else 0.0

        physical_json.append({
            'id': pa.id,
            'name': pa.name,
            'value': float(val),
            'appreciation_rate': float(pa.appreciation_rate or 0),
            'location': pa.location or '',
            'storage_costs_monthly': float(pa.storage_costs_monthly or 0),
            'is_sold': bool(pa.is_sold),
            'sale_date': pa.sale_date.strftime('%Y-%m-%d') if pa.sale_date else '',
            'sale_date_display': pa.sale_date.strftime('%d.%m.%Y') if pa.sale_date else '',
            'acquisition_date': pa.acquisition_date.strftime('%Y-%m-%d') if pa.acquisition_date else '',
            'acquisition_date_display': pa.acquisition_date.strftime('%d.%m.%Y') if pa.acquisition_date else '',
            'snapshots': snaps,
            'change_abs': change_abs,
            'change_pct': round(change_pct, 2)
        })

    total_wealth = total_cash + total_depot + total_crypto + total_metals + total_other + total_physical

    # Emergency Fund Health Check calculation (unified across all active outflow sources)
    monthly_expenses = Decimal('0.00')
    for exp in CashFlowSource.objects.filter(CashFlowSource.active_on_q(ref_date=today), user=user, is_income=False):
        monthly_expenses += exp.exact_monthly_amount
    for re in RealEstate.objects.filter(user=user, is_sold=False):
        if (not re.acquisition_date or re.acquisition_date <= today) and (not re.sale_date or re.sale_date > today):
            monthly_expenses += (re.maintenance_costs_monthly or Decimal('0.00')) + (re.ancillary_costs_monthly or Decimal('0.00'))
    for pa in all_physical:
        if not pa.is_sold and (not pa.acquisition_date or pa.acquisition_date <= today) and (not pa.sale_date or pa.sale_date > today):
            monthly_expenses += (pa.storage_costs_monthly or Decimal('0.00'))
    for p in Pension.objects.filter(user=user):
        if p.monthly_contribution and p.monthly_contribution > 0 and (not p.contribution_end_date or p.contribution_end_date >= today):
            monthly_expenses += p.monthly_contribution
    for ins in InsurancePolicy.objects.filter(user=user, is_active=True, include_in_cashflow=True, linked_cash_flow__isnull=True):
        if (not ins.start_date or ins.start_date <= today) and (not ins.end_date or ins.end_date >= today):
            monthly_expenses += ins.monthly_premium_amount
    for loan in Loan.objects.filter(user=user):
        if (not loan.start_date or loan.start_date <= today) and (not loan.end_date or loan.end_date >= today):
            monthly_expenses += (loan.monthly_installment or Decimal('0.00'))
    monthly_expenses = monthly_expenses.quantize(Decimal('0.01'))
    
    target_months = 6 if getattr(profile, 'household_situation', 'standard') in {'low_income', 'single_parent', 'early_retiree'} else (2 if getattr(profile, 'household_situation', 'standard') == 'student' else 3)
    emergency_target = (monthly_expenses * Decimal(str(target_months))).quantize(Decimal('0.01'))
    emergency_months_covered = float((emergency_fund_actual / monthly_expenses).quantize(Decimal('0.1'))) if monthly_expenses > 0 else 0.0

    # Build History Chart Timeline (combining snapshots from all assets)
    history_dates = set()
    for s in asset_snapshots:
        history_dates.add(s.date)
    for s in pa_snapshots:
        history_dates.add(s.date)
    
    # Always include today
    history_dates.add(today)
    sorted_dates = sorted(list(history_dates))

    chart_labels = [d.strftime('%m/%y') for d in sorted_dates]
    chart_cash_series = []
    chart_depot_series = []
    chart_crypto_series = []
    chart_physical_series = []
    chart_total_series = []

    for d in sorted_dates:
        # Sum value for that date (or latest prior snapshot; for today fallback to live value)
        d_str = d.strftime('%Y-%m-%d')
        d_cash = 0.0
        d_depot = 0.0
        d_crypto = 0.0
        d_phys = 0.0

        for a in assets_json:
            valid_snaps = [sn for sn in a['snapshots'] if sn['date'] <= d_str]
            if valid_snaps:
                val = valid_snaps[0]['value']
            elif d == today or not a['snapshots']:
                val = a['value']
            else:
                val = a['snapshots'][-1]['value']
            if a['asset_type'] in ['cash', 'overnight']:
                d_cash += val
            elif a['asset_type'] == 'depot':
                d_depot += val
            elif a['asset_type'] in ['crypto', 'precious_metal']:
                d_crypto += val
            else:
                d_cash += val

        for pa in physical_json:
            valid_snaps = [sn for sn in pa['snapshots'] if sn['date'] <= d_str]
            if valid_snaps:
                val = valid_snaps[0]['value']
            elif d == today or not pa['snapshots']:
                val = pa['value']
            else:
                val = pa['snapshots'][-1]['value']
            d_phys += val

        chart_cash_series.append(round(d_cash, 2))
        chart_depot_series.append(round(d_depot, 2))
        chart_crypto_series.append(round(d_crypto, 2))
        chart_physical_series.append(round(d_phys, 2))
        chart_total_series.append(round(d_cash + d_depot + d_crypto + d_phys, 2))

    # Performance KPIs across all recorded assets & physical assets
    perf_change_abs = 0.0
    perf_change_pct = 0.0
    if len(chart_total_series) >= 2 and chart_total_series[0] > 0:
        perf_change_abs = round(chart_total_series[-1] - chart_total_series[0], 2)
        perf_change_pct = round((perf_change_abs / chart_total_series[0]) * 100.0, 2)

    all_perf_items = []
    for a in assets_json:
        start_val = a['snapshots'][-1]['value'] if a['snapshots'] else a['value']
        all_perf_items.append({
            'id': a['id'],
            'type': 'asset',
            'name': a['name'],
            'category': a['asset_type_display'],
            'start_value': start_val,
            'value': a['value'],
            'change_abs': round(a['change_abs'], 2),
            'change_pct': a['change_pct'],
            'has_history': len(a['snapshots']) > 0,
        })
    for pa in physical_json:
        if not pa.get('is_sold'):
            start_val = pa['snapshots'][-1]['value'] if pa['snapshots'] else pa['value']
            all_perf_items.append({
                'id': pa['id'],
                'type': 'physical',
                'name': pa['name'],
                'category': str(_("Physische Sachwerte")),
                'start_value': start_val,
                'value': pa['value'],
                'change_abs': round(pa['change_abs'], 2),
                'change_pct': pa['change_pct'],
                'has_history': len(pa['snapshots']) > 0,
            })

    best_performer = max(all_perf_items, key=lambda x: x['change_pct'], default=None)
    largest_position = max(all_perf_items, key=lambda x: x['value'], default=None)
    if largest_position and float(total_wealth) > 0:
        largest_position = {
            **largest_position,
            'share_pct': round((largest_position['value'] / float(total_wealth)) * 100.0, 1)
        }

    history_chart_json = json.dumps({
        'labels': chart_labels,
        'cash': chart_cash_series,
        'depot': chart_depot_series,
        'crypto_metals': chart_crypto_series,
        'physical': chart_physical_series,
        'total': chart_total_series,
        'allocation': {
            'cash': float(total_cash),
            'depot': float(total_depot),
            'crypto_metals': float(total_crypto + total_metals),
            'physical': float(total_physical),
            'other': float(total_other),
        }
    })

    # Forms
    asset_form = AssetForm()
    pa_form = PhysicalAssetForm()

    context = {
        'profile': profile,
        'today': today,
        'card_colors': card_colors,
        'total_wealth': total_wealth,
        **get_document_modal_context(user),
        'domain_documents': get_documents_data(user, domains=['asset', 'physical_asset']),
        'domain_documents_json': json.dumps(get_documents_data(user, domains=['asset', 'physical_asset'])['serialized_documents']),
        'total_cash': total_cash,
        'total_depot': total_depot,
        'total_crypto': total_crypto,
        'total_metals': total_metals,
        'total_physical': total_physical,
        'total_monthly_savings': total_monthly_savings,
        'total_physical_storage_costs': total_physical_storage_costs,
        'monthly_expenses': monthly_expenses,
        'emergency_fund_actual': emergency_fund_actual,
        'emergency_target': emergency_target,
        'emergency_months_covered': round(emergency_months_covered, 1),
        'assets_json': json.dumps(assets_json),
        'physical_json': json.dumps(physical_json),
        'history_chart_json': history_chart_json,
        'perf_change_abs': perf_change_abs,
        'perf_change_pct': perf_change_pct,
        'best_performer': best_performer,
        'largest_position': largest_position,
        'performance_items': sorted(all_perf_items, key=lambda x: x['value'], reverse=True),
        'asset_form': asset_form,
        'pa_form': pa_form,
    }

    return render(request, 'finance/assets_overview.html', context)


@login_required
def asset_save(request, pk=None):
    user = request.user
    instance = get_object_or_404(Asset, pk=pk, user=user) if pk else None

    if request.method == 'POST':
        form = AssetForm(request.POST, instance=instance)
        if form.is_valid():
            asset_obj = form.save(commit=False)
            asset_obj.user = user
            asset_obj.save()

            # Optional snapshot creation on save
            snap_val_str = request.POST.get('snapshot_value')
            snap_date_str = request.POST.get('snapshot_date')
            if snap_val_str and snap_date_str:
                try:
                    s_date = datetime.datetime.strptime(snap_date_str, '%Y-%m-%d').date()
                    s_val = Decimal(snap_val_str)
                    ct = ContentType.objects.get_for_model(Asset)
                    AssetSnapshot.objects.update_or_create(
                        user=user,
                        content_type=ct,
                        object_id=asset_obj.id,
                        date=s_date,
                        defaults={'value': s_val, 'notes': request.POST.get('snapshot_notes', '')}
                    )
                except (ValueError, TypeError):
                    pass

            msg = _('Asset updated successfully.') if pk else _('Asset created successfully.')
            messages.success(request, msg)
        else:
            messages.error(request, f"{_('Error saving asset')}: {form.errors.as_text()}")

    tab = request.POST.get('current_tab', 'all')
    return redirect(f"{reverse('finance:assets_overview')}?tab={tab}")


@login_required
def asset_delete(request, pk):
    asset_obj = get_object_or_404(Asset, pk=pk, user=request.user)
    name = asset_obj.name
    
    # Also delete associated snapshots
    ct = ContentType.objects.get_for_model(Asset)
    AssetSnapshot.objects.filter(user=request.user, content_type=ct, object_id=asset_obj.id).delete()
    
    asset_obj.delete()
    messages.success(request, f"{_('Asset')} '{name}' {_('was deleted.')}")
    tab = request.GET.get('tab', 'all')
    return redirect(f"{reverse('finance:assets_overview')}?tab={tab}")


@login_required
def physical_asset_save(request, pk=None):
    user = request.user
    instance = get_object_or_404(PhysicalAsset, pk=pk, user=user) if pk else None

    if request.method == 'POST':
        form = PhysicalAssetForm(request.POST, instance=instance)
        if form.is_valid():
            pa_obj = form.save(commit=False)
            pa_obj.user = user
            pa_obj.save()

            # Optional snapshot creation
            snap_val_str = request.POST.get('snapshot_value')
            snap_date_str = request.POST.get('snapshot_date')
            if snap_val_str and snap_date_str:
                try:
                    s_date = datetime.datetime.strptime(snap_date_str, '%Y-%m-%d').date()
                    s_val = Decimal(snap_val_str)
                    ct = ContentType.objects.get_for_model(PhysicalAsset)
                    AssetSnapshot.objects.update_or_create(
                        user=user,
                        content_type=ct,
                        object_id=pa_obj.id,
                        date=s_date,
                        defaults={'value': s_val, 'notes': request.POST.get('snapshot_notes', '')}
                    )
                except (ValueError, TypeError):
                    pass

            msg = _('Physical asset updated successfully.') if pk else _('Physical asset created successfully.')
            messages.success(request, msg)
        else:
            messages.error(request, f"{_('Error saving physical asset')}: {form.errors.as_text()}")

    tab = request.POST.get('current_tab') or request.GET.get('tab') or 'physical'
    return redirect(f"{reverse('finance:assets_overview')}?tab={tab}")


@login_required
def physical_asset_delete(request, pk):
    pa_obj = get_object_or_404(PhysicalAsset, pk=pk, user=request.user)
    name = pa_obj.name
    
    ct = ContentType.objects.get_for_model(PhysicalAsset)
    AssetSnapshot.objects.filter(user=request.user, content_type=ct, object_id=pa_obj.id).delete()
    
    pa_obj.delete()
    messages.success(request, f"{_('Physical asset')} '{name}' {_('was deleted.')}")
    tab = request.POST.get('current_tab') or request.GET.get('tab') or 'physical'
    return redirect(f"{reverse('finance:assets_overview')}?tab={tab}")


@login_required
def asset_snapshot_save(request):
    if request.method == 'POST':
        user = request.user
        target_type = request.POST.get('target_type', 'asset')
        target_id = request.POST.get('target_id')
        snapshot_date_str = request.POST.get('date')
        value_str = request.POST.get('value')
        notes = request.POST.get('notes', '')

        if target_type == 'physical':
            target_obj = get_object_or_404(PhysicalAsset, id=target_id, user=user)
            ct = ContentType.objects.get_for_model(PhysicalAsset)
        else:
            target_obj = get_object_or_404(Asset, id=target_id, user=user)
            ct = ContentType.objects.get_for_model(Asset)

        try:
            snap_date = datetime.datetime.strptime(snapshot_date_str, '%Y-%m-%d').date()
            val = Decimal(value_str)

            AssetSnapshot.objects.update_or_create(
                user=user,
                content_type=ct,
                object_id=target_obj.id,
                date=snap_date,
                defaults={
                    'value': val,
                    'notes': notes
                }
            )

            # Auto-update current object value if snapshot date is today or in future
            if snap_date >= timezone.now().date():
                target_obj.value = val
                target_obj.save()

            messages.success(request, _('Historical record date saved successfully.'))
        except (ValueError, TypeError) as e:
            messages.error(request, f"{_('Invalid value or date format')}: {e}")

    tab = request.POST.get('current_tab', 'all')
    return redirect(f"{reverse('finance:assets_overview')}?tab={tab}")


@login_required
def asset_snapshot_delete(request, pk):
    user = request.user
    snapshot = get_object_or_404(AssetSnapshot, id=pk, user=user)
    snapshot.delete()
    messages.success(request, _('Record date snapshot deleted.'))
    tab = request.GET.get('tab', 'all')
    return redirect(f"{reverse('finance:assets_overview')}?tab={tab}")
