class Offbeat < Formula
  include Language::Python::Virtualenv

  desc "Use your WHOOP 5.0 / MG strap on your Mac over Bluetooth, offline"
  homepage "https://getoffbeat.vercel.app/"
  url "https://files.pythonhosted.org/packages/source/o/offbeat/offbeat-0.1.0.tar.gz"
  sha256 "REPLACE_WITH_SDIST_SHA256"
  license "MIT"

  depends_on :macos
  depends_on "python@3.13"

  def install
    virtualenv_install_with_resources
  end

  test do
    assert_match version.to_s, shell_output("#{bin}/offbeat --version")
    output = shell_output("#{bin}/offbeat doctor --no-bluetooth --json")
    assert_match '"ok": true', output
  end
end
