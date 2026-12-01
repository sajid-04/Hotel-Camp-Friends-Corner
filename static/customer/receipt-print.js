document.addEventListener("DOMContentLoaded", () => {
    const paper = document.getElementById("paper-width");
    const error = document.getElementById("print-error");
    paper.addEventListener("change", () => {
        document.body.classList.toggle("wide", paper.value === "80");
    });
    document.getElementById("print-receipt").addEventListener("click", async () => {
        error.hidden = true;
        try {
            await Promise.all([...document.querySelectorAll(".receipt img")].map(image => image.decode()));
            window.print();
        } catch (exception) {
            console.error("Could not prepare the receipt for printing.", exception);
            error.textContent = "Could not prepare the receipt. Reload this page and try again.";
            error.hidden = false;
        }
    });
});
