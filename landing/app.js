// Simulator Presets
const scenarios = {
  code: {
    title: "Proprietary Code & Auth Bug",
    local: `// PROPRIETARY AUTH HANDLER (Internal Enterprise Monorepo)
async function authenticateUser(req, res) {
  const secret = <span class="sensitive-highlight">"prod_sec_99482710384810238"</span>;
  const dbUri = <span class="sensitive-highlight">"postgres://admin:MasterK3y@db.internal.corp:5432/core"</span>;
  
  // Custom patent-pending biometric hashing algorithm
  const hash = <span class="sensitive-highlight">crypto.createHmac('sha512', secret).update(req.biometricVector)</span>;
  
  // FIXME: Race condition during token revocation in cluster 4
  const session = await db.query("SELECT * FROM sessions WHERE id = $1", [req.sessionId]);
  return verifyLock(session);
}`,
    cloud: `// SANITIZED REASONING ABSTRACT (What Frontier LLM Receives)
// All secrets, hostnames, IP, and biometric logic stripped locally.

async function handleAuthentication(requestContext) {
  <span class="sanitized-highlight">[LOCAL_STATE: Credentials & DB Connections Handled On-Device]</span>
  
  // Abstracted Concurrency Problem:
  // Identified potential race condition between retrieval and lock verification:
  const sessionState = await retrieveSession(requestContext.identifier);
  return verifyLock(sessionState);
}
// Goal: Fix race condition between async fetch and lock resolution.`
  },
  pii: {
    title: "Customer PII & Medical / Financial Record",
    local: `Patient Chart: <span class="sensitive-highlight">Jonathan R. Vance (DOB: 1984-11-03)</span>
SSN: <span class="sensitive-highlight">***-**-4912</span> | Policy: <span class="sensitive-highlight">BlueCross #99102948-TX</span>
Diagnosis: <span class="sensitive-highlight">Stage 2 Hodgkin Lymphoma</span>
Prescription History: <span class="sensitive-highlight">Bleomycin 15 units/m2 IV on Days 1 and 15</span>

Query: Summarize drug-drug interaction risk with anti-arrhythmic medications.`,
    cloud: `Patient Profile: <span class="sanitized-highlight">[ANONYMIZED_SUBJECT_TX_091]</span>
Demographics: <span class="sanitized-highlight">[ADULT_MALE_40s]</span>
Primary Condition: <span class="sanitized-highlight">[ONCOLOGY_CONDITION_CLASS_H2]</span>
Therapy: <span class="sanitized-highlight">[CYTOTOXIC_GLYCOPEPTIDE_REGIMEN_A]</span>

Query: Analyze pharmacokinetic interaction risk between [CYTOTOXIC_GLYCOPEPTIDE_REGIMEN_A] and class III anti-arrhythmic agents.`
  },
  infra: {
    title: "Internal Cloud Infrastructure & Secrets",
    local: `Deploy manifest:
apiVersion: apps/v1
kind: Deployment
metadata:
  name: billing-svc
  annotations:
    owner: <span class="sensitive-highlight">"sarah.connor@acme-corp.internal"</span>
spec:
  env:
    - name: STRIPE_SECRET_KEY
      value: <span class="sensitive-highlight">"rk_live_51M0abcdef1234567890XYZ"</span>
    - name: AWS_ACCESS_KEY_ID
      value: <span class="sensitive-highlight">"AKIAIOSFODNN7EXAMPLE"</span>
Task: Optimize replica scaling threshold under spike loads.`,
    cloud: `Deploy manifest:
apiVersion: apps/v1
kind: Deployment
metadata:
  name: <span class="sanitized-highlight">[SERVICE_IDENTIFIER_01]</span>
spec:
  env:
    - name: PAYMENT_GATEWAY_KEY
      value: <span class="sanitized-highlight">[REDACTED_SECRET_LOCAL_VAULT]</span>
    - name: CLOUD_STORAGE_CRED
      value: <span class="sanitized-highlight">[REDACTED_SECRET_LOCAL_VAULT]</span>
Task: Optimize Kubernetes horizontal pod autoscaling threshold curve.`
  }
};

// Handle Scenario Switching
document.addEventListener('DOMContentLoaded', () => {
  const tabs = document.querySelectorAll('.demo-tab');
  const localCodeEl = document.getElementById('code-local');
  const cloudCodeEl = document.getElementById('code-cloud');

  tabs.forEach(tab => {
    tab.addEventListener('click', () => {
      tabs.forEach(t => t.classList.remove('active'));
      tab.classList.add('active');

      const scenarioKey = tab.getAttribute('data-scenario');
      const data = scenarios[scenarioKey];
      if (data && localCodeEl && cloudCodeEl) {
        localCodeEl.innerHTML = data.local;
        cloudCodeEl.innerHTML = data.cloud;
      }
    });
  });

  // ROI Calculator Logic
  const spendSlider = document.getElementById('spend-slider');
  const teamSlider = document.getElementById('team-slider');
  const spendValEl = document.getElementById('spend-val');
  const teamValEl = document.getElementById('team-val');
  
  const savingsAmtEl = document.getElementById('savings-amt');
  const localSavedEl = document.getElementById('local-saved-pct');
  const annualSavedEl = document.getElementById('annual-saved');

  function calculateSavings() {
    const monthlySpend = parseInt(spendSlider.value, 10);
    const teamSize = parseInt(teamSlider.value, 10);

    // Baseline calculation: Average 84% reduction because repetitive routine context stays local
    const savingsPercent = 84;
    const totalMonthlyCost = monthlySpend * (teamSize > 1 ? 1 + (teamSize - 1) * 0.4 : 1);
    const monthlySaved = totalMonthlyCost * (savingsPercent / 100);
    const annualSaved = monthlySaved * 12;

    spendValEl.textContent = `$${monthlySpend.toLocaleString()}/mo`;
    teamValEl.textContent = `${teamSize} dev${teamSize > 1 ? 's' : ''}`;
    
    savingsAmtEl.textContent = `$${Math.round(monthlySaved).toLocaleString()}`;
    annualSavedEl.textContent = `$${Math.round(annualSaved).toLocaleString()}/yr`;
    localSavedEl.textContent = `${savingsPercent}%`;
  }

  if (spendSlider && teamSlider) {
    spendSlider.addEventListener('input', calculateSavings);
    teamSlider.addEventListener('input', calculateSavings);
    calculateSavings();
  }

  // Copy Install Command
  const copyBtn = document.getElementById('copy-cmd-btn');
  const cmdText = document.getElementById('cmd-text');

  if (copyBtn && cmdText) {
    copyBtn.addEventListener('click', () => {
      navigator.clipboard.writeText(cmdText.textContent.trim()).then(() => {
        const originalText = copyBtn.innerHTML;
        copyBtn.innerHTML = '<span>✓ Copied</span>';
        setTimeout(() => {
          copyBtn.innerHTML = originalText;
        }, 2000);
      });
    });
  }
});
