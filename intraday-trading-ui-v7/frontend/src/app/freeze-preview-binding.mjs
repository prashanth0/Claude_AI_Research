function candidateIdentity(candidate) {
  if (!candidate || typeof candidate !== 'object') return null;
  try {
    const serialized = JSON.stringify(candidate);
    return serialized === undefined ? null : serialized;
  } catch {
    return null;
  }
}

export class FreezePreviewBinding {
  sequence = 0;
  activeToken = null;
  activeIdentity = null;
  acceptedIdentity = null;
  failedIdentity = null;
  report = null;
  state = 'idle';

  begin(candidate) {
    const identity = candidateIdentity(candidate);
    const token = ++this.sequence;
    this.activeToken = token;
    this.activeIdentity = identity;
    this.acceptedIdentity = null;
    this.failedIdentity = null;
    this.report = null;
    this.state = identity === null ? 'failed' : 'pending';
    return token;
  }

  accept(token, selectedCandidate, report) {
    if (!this.isCurrent(token, selectedCandidate)) return false;
    this.activeToken = null;
    this.acceptedIdentity = this.activeIdentity;
    this.failedIdentity = null;
    this.activeIdentity = null;
    this.report = report;
    this.state = 'ready';
    return true;
  }

  fail(token, selectedCandidate) {
    if (!this.isCurrent(token, selectedCandidate)) return false;
    this.failedIdentity = this.activeIdentity;
    this.activeToken = null;
    this.activeIdentity = null;
    this.acceptedIdentity = null;
    this.report = null;
    this.state = 'failed';
    return true;
  }

  invalidate() {
    this.sequence += 1;
    this.activeToken = null;
    this.activeIdentity = null;
    this.acceptedIdentity = null;
    this.failedIdentity = null;
    this.report = null;
    this.state = 'idle';
  }

  reportFor(candidate) {
    return this.state === 'ready' && this.identityMatches(candidate, this.acceptedIdentity)
      ? this.report
      : null;
  }

  pendingFor(candidate) {
    return this.state === 'pending' && this.identityMatches(candidate, this.activeIdentity);
  }

  failedFor(candidate) {
    return this.state === 'failed' && this.identityMatches(candidate, this.failedIdentity);
  }

  canConfirm(candidate, modalOpen, submitting) {
    return Boolean(
      modalOpen &&
      !submitting &&
      this.reportFor(candidate)?.decision === 'UNIQUE_RULE_ELIGIBLE'
    );
  }

  isCurrent(token, selectedCandidate) {
    return (
      this.state === 'pending' &&
      token === this.activeToken &&
      this.identityMatches(selectedCandidate, this.activeIdentity)
    );
  }

  identityMatches(candidate, identity) {
    return identity !== null && candidateIdentity(candidate) === identity;
  }
}
