export class BaselineDetailBinding {
  sequence = 0;

  begin() {
    return ++this.sequence;
  }

  isCurrent(request) {
    return request === this.sequence;
  }

  invalidate() {
    this.sequence += 1;
  }
}
