# ifinsure - Insurance Agency Management System

A professional, minimal-dependency Django application for managing insurance operations. Built with a focus on clean code, business logic, and a sleek user interface.

## 🚀 Features

### Core Functionality
- **User Management** - Custom user model with role-based access (Customer, Agent, Staff, Admin)
- **Policy Management** - Products, applications, and active policies with workflow
- **Claims Processing** - Full claims lifecycle from submission to payment
- **Billing & Payments** - Invoice generation and payment tracking
- **Notifications** - In-app, email and SMS (SMS through [Notify](docs/notify-integration.md), sandbox-verified, off by default)
- **Audit Logging** - Comprehensive activity tracking for compliance

### User Roles
| Role | Capabilities |
|------|-------------|
| **Customer** | View policies, submit claims, pay invoices |
| **Agent** | Review applications, manage client policies |
| **Staff** | Process claims, manage billing |
| **Admin** | Full system access, integrations, reports |

## 🖼️ Screenshots

The interface is built on the [ifinsta/ui-skill](https://github.com/ifinsta/ui-skill) kit, the same one used across the ifinsta product suite, so it looks and behaves like the other products: a quiet sidebar, plain tables, and a status shown as a word on a tint rather than by colour alone. These pictures are of seeded, fictional records in a throw-away test database, not of real data. [`tools/ui_screenshots.py`](tools/ui_screenshots.py) regenerates them.

**CRM dashboard** in light and dark:

| Light | Dark |
|---|---|
| ![CRM dashboard in light mode: counts, follow-ups due today, featured products, recent customers and leads](docs/images/ui-crm-light.png) | ![CRM dashboard in dark mode](docs/images/ui-crm-dark.png) |

**Integrations**: a configuration with its connection status, usage and recent activity, then the activity log:

| Configuration (light) | Configuration (dark) |
|---|---|
| ![An integration configuration: details, connection status, usage and recent activity](docs/images/ui-integration-light.png) | ![The same configuration in dark mode](docs/images/ui-integration-dark.png) |

| Activity log | Wallet (dark) |
|---|---|
| ![Integration activity log with status words and response times](docs/images/ui-logs-light.png) | ![Wallet showing funding as unavailable, with a plain warning](docs/images/ui-wallet-dark.png) |

**On a phone** (390 px wide), the sidebar becomes a scrolling bar and the counts stack:

<img src="docs/images/ui-crm-light-phone.png" alt="The CRM dashboard in a 390 px wide window" width="300">

Regenerate every image with:

```bash
DJANGO_SETTINGS_MODULE=config.settings.ci python tools/ui_screenshots.py \
  --shots /path/to/ui-skill/skills/ui/scripts/shots.py
```

It needs Chrome or Chromium and Pillow, and touches no real database.

## 📋 Requirements

- Python 3.11+
- Django 5.1+
- Container Runtime (Docker & Docker Compose) - *Recommended for production*

## ⚡ Quick Setup (Recommended)

The easiest way to get started is using our one-step deployment script.

### Local Development / Quick Start
```bash
# Make the script executable
chmod +x provisioning/deploy.sh

# Run the deployment script
./provisioning/deploy.sh
```

### Production Deployment (with SSL)
```bash
./provisioning/deploy.sh --domain yourdomain.com --email admin@yourdomain.com
```

### Fresh Re-installation (Full Reset)
If you need to wipe existing data and start completely fresh:
```bash
./provisioning/deploy.sh --domain yourdomain.com --email admin@yourdomain.com --reset
```

This will automatically:
- Check and install dependencies (Docker, etc.)
- Set up a production-ready PostgreSQL & Redis environment
- Obtain and configure SSL via Let's Encrypt
- Handle database migrations and static files
- Start the application with Gunicorn behind Nginx

---

## 🛠️ Manual Installation (Development)

If you prefer to run the application locally without Docker:

### 1. Clone the repository
```bash
git clone <repository-url>
cd ifinsure
```

### 2. Create virtual environment
```bash
python -m venv venv

# Windows
.\venv\Scripts\activate

# macOS/Linux
source venv/bin/activate
```

### 3. Install dependencies
```bash
# Development
pip install -r requirements/development.txt

# Production
pip install -r requirements/production.txt
```

### 4. Configure environment
```bash
# Copy example environment file
cp .env.example .env

# Edit .env with your settings
```

### 5. Run migrations
```bash
python manage.py migrate
```

### 6. Create superuser
```bash
python manage.py createsuperuser
```

### 7. Run development server
```bash
python manage.py runserver
```

Visit http://127.0.0.1:8000/

## 📁 Project Structure

```
ifinsure/
├── apps/
│   ├── core/           # Base models, utilities, mixins
│   ├── accounts/       # User authentication & profiles
│   ├── policies/       # Insurance products & policies
│   ├── claims/         # Claims management
│   ├── billing/        # Invoicing & payments
│   ├── dashboard/      # Role-based dashboards
│   └── integrations/   # Third-party integrations (Phase 2)
├── config/
│   ├── settings/
│   │   ├── base.py
│   │   ├── development.py
│   │   └── production.py
│   ├── urls.py
│   └── wsgi.py
├── static/
│   ├── ui/                 # ifinsta/ui-skill kit (ui.css, js/, icons/sprite.svg)
│   ├── css/
│   │   └── ifinsure.css    # the few app-specific rules on top of the kit
│   └── js/
│       └── ifinsure.js     # behaviours behind data-app hooks (no inline scripts)
├── templates/
│   ├── accounts/
│   ├── policies/
│   ├── claims/
│   ├── billing/
│   ├── dashboard/
│   ├── integrations/
│   ├── includes/
│   ├── errors/
│   └── base.html
├── docs/
│   ├── design/         # design briefs and the UI redesign evidence receipt
│   └── images/         # README screenshots
├── tools/
│   ├── ui_screenshots.py   # regenerates docs/images
│   └── notify_e2e.sh       # tests against a real Notify stack (sandbox)
├── requirements/
│   ├── base.txt
│   ├── development.txt
│   └── production.txt
├── manage.py
└── README.md
```

## 🎨 Design System

The web interface uses the [ifinsta/ui-skill](https://github.com/ifinsta/ui-skill) kit, vendored in `static/ui/`:
- BEM components (`c-*`), layout objects (`o-*`) and utilities (`u-*`); the few app-specific rules are in `static/css/ifinsure.css`
- Themes and density come from `data-theme`, `data-brand` and `data-density` on `<html>`; ifinsure uses the `forest` brand with light and dark modes
- A strict Content Security Policy: no inline styles, scripts or event handlers, and no gradients (a test enforces this)
- Status is always a word on a tint (`c-status`), never colour alone
- Behaviours live in `static/js/ifinsure.js`, wired through `data-app` hooks

Emails and PDFs are the exception: they keep inline, solid-colour styles and table layout because mail clients and the PDF renderer ignore external CSS.

See [`docs/design/ui-redesign-evidence.md`](docs/design/ui-redesign-evidence.md) for what has and has not been verified.

## 📊 Database Models

### Core Models
- `AuditLog` - Activity tracking

### Accounts Models
- `User` - Custom user with email authentication
- `Profile` - Extended user information

### Policy Models
- `InsuranceProduct` - Available insurance products
- `Policy` - Active insurance policies
- `PolicyApplication` - Policy applications in workflow
- `PolicyDocument` - Attached documents

### Claims Models
- `Claim` - Insurance claims
- `ClaimDocument` - Supporting documents
- `ClaimNote` - Internal/external notes
- `ClaimStatusHistory` - Audit trail

### Billing Models
- `Invoice` - Customer invoices
- `Payment` - Payment records

## 🔐 Security

- CSRF protection enabled
- Secure password hashing
- Session security
- Role-based access control
- Audit logging for sensitive actions

## 🚀 Deployment

### Production Checklist
- [ ] Set `DEBUG=False`
- [ ] Configure `ALLOWED_HOSTS`
- [ ] Set strong `SECRET_KEY`
- [ ] Configure PostgreSQL
- [ ] Enable HTTPS
- [ ] Set up static file serving
- [ ] Configure email backend
- [ ] Set up logging

### Docker Deployment (Recommended)

The system uses a comprehensive provisioning setup located in the `provisioning/` directory.

```bash
# Deploy locally or for testing
./provisioning/deploy.sh

# Deploy to production with SSL
./provisioning/deploy.sh -d example.com -e admin@example.com
```

Refer to [provisioning/README.md](provisioning/README.md) for detailed documentation on Docker services, SSL management, and production configuration.

## 📝 Environment Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `DJANGO_SECRET_KEY` | Secret key for Django | Required |
| `DJANGO_DEBUG` | Debug mode | False |
| `DJANGO_ALLOWED_HOSTS` | Allowed hosts | localhost |
| `DB_NAME` | Database name | ifinsure_db |
| `DB_USER` | Database user | - |
| `DB_PASSWORD` | Database password | - |
| `DB_HOST` | Database host | localhost |
| `DB_PORT` | Database port | 5432 |

## 🗺️ Roadmap

See [PRODUCTION_READY_PLAN.md](.agent/artifacts/PRODUCTION_READY_PLAN.md) for detailed implementation plan.

### Phase 1: Foundation (Week 1)
- Environment configuration
- PostgreSQL migration
- Security hardening
- Logging setup

### Phase 2: Integrations (Week 2)
- Integrations Center app
- M-Pesa integration
- SMS gateway
- Email service

### Phase 3: Features (Week 3)
- Email notifications
- PDF generation
- REST API
- Background tasks

### Phase 4: Quality (Week 4)
- Unit tests
- Integration tests
- Security testing
- Performance testing

### Phase 5: Deployment (Week 5)
- Docker configuration
- CI/CD pipeline
- Production deployment

### Phase 6: Monitoring (Week 6)
- Application monitoring
- Health checks
- Backup & recovery

## 🤝 Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Write tests
5. Submit a pull request

## 📄 License

This project is licensed under the MIT License.

## 📞 Support

For support, please contact: support@ifinsure.com
