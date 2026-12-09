"""Build small deterministic synthetic fixtures with native and image-only pages."""

from pathlib import Path

import pypdfium2 as pdfium
from reportlab.graphics import renderPDF
from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.shapes import Drawing
from reportlab.pdfgen import canvas
from reportlab.platypus import Table, TableStyle
from reportlab.lib import colors

FIXTURES = Path(__file__).with_name("fixtures")


def page(pdf, heading, body):
    pdf.setFont("Helvetica-Bold", 22)
    pdf.drawString(46, 520, heading)
    pdf.setFont("Helvetica", 14)
    pdf.drawString(46, 468, body)
    pdf.showPage()


def build():
    FIXTURES.mkdir(exist_ok=True)
    def document(name):
        return canvas.Canvas(str(FIXTURES / name), pagesize=(480, 580), invariant=1)
    pdf = document("listing.pdf")
    page(pdf, "Operations Coordinator", "Schedule interviews for the Cedar clinic.")
    pdf.save()
    pdf = document("resume.pdf")
    page(pdf, "Robin Cedar", "Experience in scheduling and records review.")
    page(pdf, "Education", "Completed the Harbor training program.")
    pdf.save()
    pdf = document("table.pdf")
    pdf.setFont("Helvetica-Bold", 22)
    pdf.drawString(46, 520, "Staffing plan")
    table = Table([["Team", "Open roles"], ["Cedar", "12"], ["Harbor", "7"]],
                  colWidths=[175, 150], rowHeights=38)
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 1, colors.black),
                               ("FONTSIZE", (0, 0), (-1, -1), 15),
                               ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    table.wrapOn(pdf, 400, 300)
    table.drawOn(pdf, 46, 350)
    pdf.save()
    pdf = document("chart-formula.pdf")
    pdf.setFont("Helvetica-Bold", 20)
    pdf.drawString(40, 530, "Clinic visits")
    drawing = Drawing(360, 250)
    chart = VerticalBarChart()
    chart.x, chart.y, chart.width, chart.height = 40, 35, 290, 160
    chart.data = [(12, 7, 15)]
    chart.categoryAxis.categoryNames = ["Cedar", "Harbor", "Lake"]
    chart.valueAxis.valueMin, chart.valueAxis.valueMax, chart.valueAxis.valueStep = 0, 20, 5
    chart.bars[0].fillColor = colors.steelblue
    chart.barLabels.nudge, chart.barLabelFormat = 8, "%d"
    drawing.add(chart)
    renderPDF.draw(drawing, pdf, 50, 250)
    pdf.setFont("Times-Italic", 25)
    pdf.drawCentredString(240, 170, "E = mc")
    pdf.setFont("Times-Roman", 14)
    pdf.drawString(277, 181, "2")
    pdf.save()
    with pdfium.PdfDocument(FIXTURES / "listing.pdf") as doc:
        img = doc[0].render(scale=2).to_pil().convert("RGB")
        img.save(FIXTURES / "listing.png")
        img.save(FIXTURES / "listing.jpg", quality=90)
    pdf = document("scan.pdf")
    pdf.drawImage(str(FIXTURES / "listing.png"), 0, 0, 480, 580)
    pdf.save()


if __name__ == "__main__":
    build()
