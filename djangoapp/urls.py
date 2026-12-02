from django.contrib.auth import views as auth_views
from django.urls import path

from . import views as v
from . import views_manage as m
from . import views_products as pr

urlpatterns = [
    # public
    path('', v.home, name='home'),
    path('accounts/', v.accounts, name='accounts'),
    path('loan-products/', v.loan_products, name='loan_products'),
    path('offers/', pr.offers, name='offers'),
    path('cards/', pr.cards, name='cards'),
    path('cards/<int:pk>/', pr.card_detail, name='card_detail'),
    path('cards/<int:pk>/apply/', pr.card_apply, name='card_apply'),
    path('deposits/', pr.deposits, name='deposits'),
    path('deposits/<int:pk>/apply/', pr.deposit_apply, name='deposit_apply'),
    path('my-deposits/<int:pk>/', pr.deposit_detail, name='deposit_detail'),
    path('my-deposits/<int:pk>/pay/', pr.deposit_pay, name='deposit_pay'),
    path('my-deposits/<int:pk>/close/', pr.deposit_close, name='deposit_close'),
    path('rewards/', pr.rewards, name='rewards'),
    path('rewards/<int:pk>/redeem/', pr.redeem, name='redeem'),
    path('my-applications/', pr.my_applications, name='my_applications'),
    path('my-enquiries/', pr.my_enquiries, name='my_enquiries'),
    path('api/deposit-calc/', pr.deposit_calc_api, name='deposit_calc_api'),
    path('contacts/', v.contact, name='contacts'),
    path('rates/', v.rates, name='rates'),
    path('set-theme/<str:mode>/', v.set_theme, name='set_theme'),
    path('api/check-username/', v.check_username, name='check_username'),
    path('api/lookup-account/', v.lookup_account, name='lookup_account'),
    path('api/emi/', v.emi_api, name='emi_api'),

    # authentication
    path('signup/', v.signup, name='signup'),
    path('login/', v.login_view, name='login'),
    path('logout/', v.logout_view, name='logout'),
    path('profile/', v.profile, name='profile'),
    path('access-denied/', v.access_denied, name='access_denied'),
    path('password-change/', auth_views.PasswordChangeView.as_view(
        template_name='djangoapp/password_change.html', success_url='/profile/'), name='password_change'),

    # dashboards
    path('admin-dashboard/', v.admin_dashboard, name='admin_dashboard'),
    path('user-dashboard/', v.user_dashboard, name='user_dashboard'),
    path('customers/', v.admin_customers, name='admin_customers'),
    path('all-transactions/', v.admin_transactions, name='admin_transactions'),
    path('delete-user/<int:user_id>/', v.delete_user, name='delete_user'),
    path('toggle-user/<int:user_id>/', v.toggle_user_active, name='toggle_user_active'),
    path('staff-dashboard/', m.staff_dashboard, name='staff_dashboard'),

    # accounts
    path('create-account/', v.create_account, name='create_account'),
    path('manage-accounts/', v.manage_accounts, name='manage_accounts'),
    path('account/<int:pk>/', v.account_detail, name='account_detail'),
    path('edit-account/<int:account_id>/', v.edit_account, name='edit_account'),
    path('delete-account/<int:account_id>/', v.delete_account, name='delete_account'),
    path('freeze-account/<int:account_id>/', v.toggle_freeze, name='toggle_freeze'),
    path('download-aadhaar/<int:account_id>/', v.download_aadhaar, name='download_aadhaar'),

    # money
    path('account/<int:pk>/deposit/', v.money_view, {'kind': 'deposit'}, name='deposit'),
    path('account/<int:pk>/withdraw/', v.money_view, {'kind': 'withdraw'}, name='withdraw'),
    path('account/<int:pk>/transfer/', v.transfer, name='transfer'),
    path('account/<int:pk>/statement/', v.statement, name='statement'),
    path('account/<int:pk>/beneficiary/add/', v.add_beneficiary, name='add_beneficiary'),
    path('account/<int:pk>/beneficiary/<int:bene_id>/delete/', v.delete_beneficiary, name='delete_beneficiary'),

    # loans
    path('loans/', v.loan_list, name='loan_list'),
    path('loans/apply/', v.loan_apply, name='loan_apply'),
    path('loans/<int:pk>/', v.loan_detail, name='loan_detail'),
    path('loans/<int:pk>/pay-emi/', v.loan_pay_emi, name='loan_pay_emi'),
    path('manage-loans/', v.admin_loans, name='admin_loans'),
    path('manage-loans/<int:pk>/verify-documents/', v.loan_verify_docs, name='loan_verify_docs'),
    path('manage-loans/<int:pk>/<str:action>/', v.loan_decision, name='loan_decision'),
    path('loans/<int:pk>/document/', v.download_loan_document, name='download_loan_document'),

    # admin inbox
    path('inbox/', v.admin_messages, name='admin_messages'),
    path('inbox/<int:pk>/resolve/', v.resolve_message, name='resolve_message'),
    path('inbox/<int:pk>/reply/', v.reply_message, name='reply_message'),
    path('inbox/<int:pk>/in-progress/', v.ticket_in_progress, name='ticket_in_progress'),

    # admin / staff: banking modules
    path('manage/offers/', m.manage_offers, name='manage_offers'),
    path('manage/offers/new/', m.offer_create, name='offer_create'),
    path('manage/offers/<int:pk>/edit/', m.offer_edit, name='offer_edit'),
    path('manage/offers/<int:pk>/toggle/', m.offer_toggle, name='offer_toggle'),
    path('manage/offers/<int:pk>/delete/', m.offer_delete, name='offer_delete'),
    path('manage/cards/', m.manage_card_products, name='manage_card_products'),
    path('manage/cards/new/', m.card_product_create, name='card_product_create'),
    path('manage/cards/<int:pk>/edit/', m.card_product_edit, name='card_product_edit'),
    path('manage/cards/<int:pk>/delete/', m.card_product_delete, name='card_product_delete'),
    path('manage/card-applications/', m.manage_card_applications, name='manage_card_applications'),
    path('manage/card-applications/<int:pk>/<str:action>/', m.card_decision, name='card_decision'),
    path('manage/rewards/', m.manage_rewards, name='manage_rewards'),
    path('manage/rewards/rules/', m.manage_rewards, {'tab': 'rules'}, name='manage_rewards_rules'),
    path('manage/rewards/items/', m.manage_rewards, {'tab': 'items'}, name='manage_rewards_items'),
    path('manage/rewards/rules/new/', m.reward_rule_edit, name='reward_rule_create'),
    path('manage/rewards/rules/<int:pk>/edit/', m.reward_rule_edit, name='reward_rule_edit'),
    path('manage/rewards/rules/<int:pk>/delete/', m.reward_rule_delete, name='reward_rule_delete'),
    path('manage/rewards/items/new/', m.reward_item_edit, name='reward_item_create'),
    path('manage/rewards/items/<int:pk>/edit/', m.reward_item_edit, name='reward_item_edit'),
    path('manage/rewards/items/<int:pk>/delete/', m.reward_item_delete, name='reward_item_delete'),
    path('manage/rewards/requests/<int:pk>/<str:action>/', m.redemption_decision, name='redemption_decision'),
    path('manage/deposits/', m.manage_deposits, name='manage_deposits'),
    path('manage/deposits/schemes/', m.manage_deposits, {'tab': 'schemes'}, name='manage_deposit_schemes'),
    path('manage/deposits/schemes/new/', m.scheme_edit, name='scheme_create'),
    path('manage/deposits/schemes/<int:pk>/edit/', m.scheme_edit, name='scheme_edit'),
    path('manage/deposits/schemes/<int:pk>/delete/', m.scheme_delete, name='scheme_delete'),
    path('manage/deposits/<int:pk>/<str:action>/', m.deposit_decision, name='deposit_decision'),
    path('manage/staff/', m.manage_staff, name='manage_staff'),
    path('manage/staff/new/', m.staff_create, name='staff_create'),
    path('manage/staff/<int:user_id>/edit/', m.staff_edit, name='staff_edit'),
    path('manage/reports/', m.reports, name='reports'),

    # blog (CBV)
    path('blog/', v.PostListView.as_view(), name='blog'),
    path('blog/new/', v.PostCreateView.as_view(), name='blog_new'),
    path('blog/<int:pk>/', v.PostDetailView.as_view(), name='blog_detail'),
    path('blog/<int:pk>/edit/', v.PostUpdateView.as_view(), name='blog_edit'),
    path('blog/<int:pk>/delete/', v.PostDeleteView.as_view(), name='blog_delete'),

    # password reset
    path('password-reset/', auth_views.PasswordResetView.as_view(
        template_name='djangoapp/password_reset.html', email_template_name='djangoapp/password_reset_email.html',
        subject_template_name='djangoapp/password_reset_subject.txt'), name='password_reset'),
    path('password-reset/done/', auth_views.PasswordResetDoneView.as_view(
        template_name='djangoapp/password_reset_done.html'), name='password_reset_done'),
    path('reset/<uidb64>/<token>/', auth_views.PasswordResetConfirmView.as_view(
        template_name='djangoapp/password_reset_confirm.html'), name='password_reset_confirm'),
    path('reset/done/', auth_views.PasswordResetCompleteView.as_view(
        template_name='djangoapp/password_reset_complete.html'), name='password_reset_complete'),
]
