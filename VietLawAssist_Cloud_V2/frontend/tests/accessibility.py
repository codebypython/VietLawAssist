"""Optional axe-core scan. See the isolated offline setup in RELEASE.md."""
from playwright.sync_api import sync_playwright,expect
from study_e2e import app, ORIGIN, FRONT
from browser_support import launch

def audit(browser):
    page=browser.new_page(viewport={"width":1366,"height":768},reduced_motion="reduce")
    page.goto(ORIGIN)
    page.add_script_tag(path=FRONT/"node_modules/axe-audit.js")
    problems=[]
    def scan(name):
        page.evaluate("document.fonts.ready")
        page.wait_for_function("!document.documentElement.classList.contains('theme-switching')")
        result=page.evaluate("""async()=> {
          const audit=await axe.run({runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']}})
          return audit.violations.map(v=>[v.id,v.nodes.length,v.nodes[0].target,v.nodes[0].failureSummary.slice(0,240)])
        }""")
        print(name,result,flush=True)
        problems.extend(result)
    def button(name):
        return page.get_by_role("button",name=name,exact=True)
    scan("Home")
    button("Giao diện tối").click()
    scan("Dark")
    page.locator(".example").nth(6).click()
    page.locator(".send").click()
    expect(page.locator(".answer-body")).to_be_visible()
    scan("Answer dark")
    button("Giao diện sáng").click()
    scan("Answer")
    page.locator(".source-row").first.click()
    expect(page.get_by_role("dialog")).to_contain_text("651")
    scan("Source")
    page.keyboard.press("Escape")
    button("Tra cứu luật").click()
    expect(page.locator(".library .source-row").first).to_be_visible()
    scan("Law")
    button("Giáo trình").click()
    expect(page.locator(".chapters")).to_be_visible()
    scan("Curriculum")
    button("Kiểm chứng").click()
    expect(page.get_by_role("tab").first).to_be_visible()
    scan("Tools")
    page.locator(".health").click()
    expect(page.locator(".health-list")).to_be_visible()
    scan("Status")
    page.set_viewport_size({"width":390,"height":844})
    button("Mở menu").click()
    scan("Navigation")
    assert not problems

if __name__=="__main__":
    with app(),sync_playwright() as driver:
        browser=launch(driver)
        try:
            audit(browser)
        finally:
            browser.close()
